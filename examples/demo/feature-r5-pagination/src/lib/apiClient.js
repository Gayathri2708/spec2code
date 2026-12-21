// Shared HTTP client used by notifications and auth. Changes here affect several modules.
const DEFAULT_TIMEOUT_MS = 15000; // evaluator list was timing out in staging

async function request(url, { method = 'GET', body, headers = {}, timeoutMs = DEFAULT_TIMEOUT_MS } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json', ...headers },
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    return { status: res.status, data: await res.json().catch(() => null) };
  } finally {
    clearTimeout(timer);
  }
}

module.exports = { request, DEFAULT_TIMEOUT_MS };
