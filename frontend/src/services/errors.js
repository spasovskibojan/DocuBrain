const NO_RESPONSE = 'The server did not respond. It may be restarting, so please try again in a minute.';

export function errorMessage(err, fallback) {
  if (!err.response) return NO_RESPONSE;
  const detail = err.response.data?.detail;
  // If FastAPI returns a Pydantic validation error (array of objects), stringify it
  if (Array.isArray(detail)) return detail.map(e => e.msg.replace(/^Value error, /, '')).join(', ');
  return typeof detail === 'string' && detail ? detail : fallback;
}
