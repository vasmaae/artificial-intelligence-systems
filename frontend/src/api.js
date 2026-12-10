async function request(path, options) {
  const response = await fetch(`/api/${path}`, options);
  const contentType = response.headers.get("Content-Type");
  const payload = contentType?.includes("application/json") ? await response.json() : null;
  if (!response.ok || payload === null) {
    throw new Error(payload?.error ?? `Сервер вернул HTTP ${response.status}.`);
  }
  return payload;
}

export const loadTickets = (params) => request(`tickets?${new URLSearchParams(params)}`);

export const post = (path, payload) => write("POST", path, payload);
export const patch = (path, payload) => write("PATCH", path, payload);
export const remove = (path) => request(path, {method: "DELETE"});

function write(method, path, payload) {
  const file = payload instanceof File;
  return request(path, {
    method,
    headers: {"Content-Type": file ? "text/csv" : "application/json"},
    body: file ? payload : JSON.stringify(payload),
  });
}
