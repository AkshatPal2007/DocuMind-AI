import { useState, useRef, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../contexts/useAuth';
import { api } from '../api/client';
import DocumentList from '../components/chat/DocumentList';
import AgentTelemetry from '../components/chat/AgentTelemetry';
import { UserMessage, AIMessage, LoadingMessage } from '../components/chat/ChatMessages';
import ModelSelector from '../components/ModelSelector';
import { addActivityEvent } from '../lib/activityLog';
import { getSensitivityProfile, loadAppSettings } from '../lib/userPreferences';

export default function CommandCenter() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [selectedDoc, setSelectedDoc] = useState(null);
  const { user } = useAuth();
  const [metadata, setMetadata] = useState(null);
  const [deep, setDeep] = useState(false);
  const [selectedModel, setSelectedModel] = useState(null);
  const [selectedModelName, setSelectedModelName] = useState(null);
  const [appSettings, setAppSettings] = useState(() => loadAppSettings());
  const feedRef = useRef(null);

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    if (feedRef.current) {
      feedRef.current.scrollTop = feedRef.current.scrollHeight;
    }
  }, [messages, loading]);

  useEffect(() => {
    const syncSettings = () => setAppSettings(loadAppSettings());
    window.addEventListener('focus', syncSettings);
    window.addEventListener('storage', syncSettings);
    return () => {
      window.removeEventListener('focus', syncSettings);
      window.removeEventListener('storage', syncSettings);
    };
  }, []);

  const sendQuery = useCallback(async () => {
    const question = input.trim();
    if (!question || loading) return;

    const retrievalK = appSettings.retrievalK;
    const llmSensitivity = appSettings.llmSensitivity;

    setInput('');
    setMessages(prev => [...prev, { role: 'user', text: question }]);
    setLoading(true);

    setMetadata(null);
    try {
      const result = await api.agentChat(question, retrievalK, deep ? selectedModel : null, selectedDoc, llmSensitivity, deep);
      setMetadata(result.metadata);
      setMessages(prev => [...prev, {
        role: 'ai',
        text: result.answer,
        metadata: result.metadata,
        sources: result.sources,
      }]);

      addActivityEvent(user.id, {
        type: 'query',
        status: 'success',
        question,
        model: result.metadata.model || 'Keyword search',
        document: selectedDoc || 'All documents',
        sensitivity: llmSensitivity,
        retrievalK,
        modelCalls: result.metadata.embedding_calls + result.metadata.generation_calls,
      });

    } catch (err) {
      setMessages(prev => [...prev, {
        role: 'ai',
        text: `Error: ${err.message}`,
      }]);
      addActivityEvent(user.id, {
        type: 'query',
        status: 'error',
        question,
        model: selectedModelName || selectedModel || 'Automatic',
        document: selectedDoc || 'All documents',
        sensitivity: llmSensitivity,
        retrievalK,
        error: err.message,
      });
    } finally {
      setLoading(false);
    }
  }, [appSettings, deep, input, loading, selectedDoc, selectedModel, selectedModelName, user.id]);

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendQuery();
    }
  };

  return (
    <main className="flex-1 bg-base flex flex-col h-full overflow-hidden">
      <div className="flex-1 flex flex-col sm:flex-row min-h-0 overflow-hidden">
        {/* Left: Document List */}
        <DocumentList selectedDoc={selectedDoc} onSelectDoc={setSelectedDoc} />

        {/* Center: Chat */}
        <div className="flex-1 flex flex-col min-w-0 min-h-0 bg-base relative">
          {/* Feed Header */}
          <div className="px-6 py-4 border-b border-border bg-base sticky top-0 z-10 flex justify-between items-center">
            <div>
              <h2 className="text-[20px] font-semibold tracking-[-0.01em] text-text-primary">Active Interrogation Session</h2>
            </div>
            <div className="flex gap-2 items-center">
              <label className="flex items-center gap-2 text-[13px]">
                <input type="checkbox" checked={deep} onChange={event => setDeep(event.target.checked)} />
                Deeper search
              </label>
              {deep && <ModelSelector
                selectedModel={selectedModel} 
                onModelChange={(id, name) => {
                  setSelectedModel(id);
                  setSelectedModelName(name);
                }} 
              />}
              <span className="text-[11px] font-bold tracking-[0.05em] border border-border bg-surface-raised text-text-secondary px-2 py-1 rounded flex items-center gap-1">
                <span className="material-symbols-outlined text-[14px]">tune</span>
                {getSensitivityProfile(appSettings.llmSensitivity).label}
              </span>
              <span className="text-[11px] font-bold tracking-[0.05em] border border-border bg-surface-raised text-text-secondary px-2 py-1 rounded flex items-center gap-1">
                <span className="material-symbols-outlined text-[14px]">layers</span>
                Top-{appSettings.retrievalK}
              </span>
              <span className="text-[11px] font-bold tracking-[0.05em] border border-border bg-surface-raised text-text-secondary px-2 py-1 rounded flex items-center gap-1 cursor-pointer hover:border-accent transition-colors">
                <span className="material-symbols-outlined text-[14px]">history</span> History
              </span>
              <span className="text-[11px] font-bold tracking-[0.05em] border border-border bg-surface-raised text-text-secondary px-2 py-1 rounded flex items-center gap-1 cursor-pointer hover:border-accent transition-colors">
                <span className="material-symbols-outlined text-[14px]">save</span> Save State
              </span>
            </div>
          </div>

          {/* Chat Feed */}
          <div ref={feedRef} className="flex-1 overflow-y-auto p-6 flex flex-col gap-8">
            {messages.length === 0 && !loading && (
              <div className="flex-1 flex flex-col items-center justify-center text-text-muted">
                <span className="material-symbols-outlined text-[48px] mb-4 text-border-subtle" style={{ fontVariationSettings: "'wght' 200" }}>psychology</span>
                <p className="text-[14px] text-center max-w-md">
                  Ask a question about your uploaded documents to find cited passages.
                </p>
              </div>
            )}

            {messages.map((msg, i) => (
              msg.role === 'user'
                ? <UserMessage key={i} text={msg.text} />
                : <AIMessage key={i} text={msg.text} metadata={msg.metadata} sources={msg.sources} />
            ))}

            {loading && <LoadingMessage />}
          </div>

          {/* Input Area */}
          <div className="p-4 border-t border-border bg-surface-raised">
            <div className="max-w-4xl mx-auto relative group">
              <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                <span className="material-symbols-outlined text-accent">psychology</span>
              </div>
              <input
                className="w-full bg-base border border-border text-text-primary text-[14px] rounded px-10 py-3 focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent transition-all placeholder-text-secondary"
                placeholder="Ask about your documents"
                maxLength={2000}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                disabled={loading}
              />
              <div className="absolute inset-y-0 right-0 pr-2 flex items-center gap-2">
                <Link to="/dashboard" aria-label="Upload a document" className="p-1.5 text-text-secondary hover:text-accent transition-colors rounded">
                  <span className="material-symbols-outlined text-[20px]">attach_file</span>
                </Link>
                <button
                  onClick={sendQuery}
                  disabled={loading || !input.trim()}
                  className="p-1.5 bg-accent text-white hover:opacity-90 transition-colors rounded cursor-pointer disabled:opacity-50"
                >
                  <span className="material-symbols-outlined text-[20px]">send</span>
                </button>
              </div>
            </div>
            <div className="max-w-4xl mx-auto mt-2 flex justify-between items-center text-[12px] font-medium tracking-[0.02em] text-text-secondary">
              <span>Press Enter to submit</span>
            </div>
          </div>
        </div>

        {/* Right: Agent Telemetry */}
        <AgentTelemetry loading={loading} metadata={metadata} />
      </div>
    </main>
  );
}
