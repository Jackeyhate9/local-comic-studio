export const API = "http://127.0.0.1:18765/api";
export async function request(path: string, init?: RequestInit) {
  const response = await fetch(API + path, {
    ...init,
    headers:
      init?.body instanceof FormData
        ? undefined
        : { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    const error = await response
      .json()
      .catch(() => ({ detail: "服务返回异常" }));
    const detail = error.detail;
    if (typeof detail === "string") throw new Error(detail);
    const entries = Array.isArray(detail)
      ? detail
      : Array.isArray(detail?.errors)
        ? detail.errors
        : [];
    const messages = [
      ...new Set(
        entries
          .map((v: { msg?: unknown; message?: unknown }) =>
            typeof v.msg === "string"
              ? v.msg
              : typeof v.message === "string"
                ? v.message
                : "",
          )
          .filter(Boolean),
      ),
    ];
    throw new Error(
      messages.length
        ? messages.slice(0, 6).join("；")
        : "请求未完成，请检查输入或稍后重试。",
    );
  }
  return response.json();
}
export const json = (data: unknown, method = "POST") => ({
  method,
  body: JSON.stringify(data),
});
