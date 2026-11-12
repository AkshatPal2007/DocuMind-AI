const ACTIVITY_KEY = 'documind_activity_log';
const MAX_EVENTS = 120;

export function getActivityLog(userId) {
  try {
    const parsed = JSON.parse(localStorage.getItem(`${ACTIVITY_KEY}:${userId}`) || '[]');
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function addActivityEvent(userId, event) {
  const entry = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    timestamp: new Date().toISOString(),
    ...event,
  };

  const next = [entry, ...getActivityLog(userId)].slice(0, MAX_EVENTS);
  localStorage.setItem(`${ACTIVITY_KEY}:${userId}`, JSON.stringify(next));
  return entry;
}

export function clearActivityLog(userId) {
  localStorage.setItem(`${ACTIVITY_KEY}:${userId}`, JSON.stringify([]));
}
