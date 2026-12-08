export function buildAuthHeaders(token, role, extra = {}) {
  const headers = { ...extra };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (role) {
    headers["X-Role"] = role;
  }
  return headers;
}

export async function apiJson(url, { method = "GET", token, role, body, signal } = {}) {
  const headers = buildAuthHeaders(
    token,
    role,
    body !== undefined ? { "Content-Type": "application/json" } : {}
  );
  const res = await fetch(url, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  });
  if (!res.ok) {
    const text = await res.text();
    let detail = `Request failed (${res.status})`;
    try {
      const parsed = JSON.parse(text);
      detail = parsed?.detail || detail;
    } catch {
      if (text) detail = text;
    }
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }
  return res.json();
}
