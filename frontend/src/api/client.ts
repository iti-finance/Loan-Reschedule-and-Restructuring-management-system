import axios, { AxiosError } from 'axios';

const TOKEN_KEY = 'lrrms_token';

// Session token lives in sessionStorage: it is cleared when the browser tab closes.
export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (t: string) => sessionStorage.setItem(TOKEN_KEY, t),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api/v1',
  timeout: 60000,
});

api.interceptors.request.use((config) => {
  const t = tokenStore.get();
  if (t) config.headers.Authorization = `Bearer ${t}`;
  return config;
});

api.interceptors.response.use(
  (r) => r,
  (error: AxiosError) => {
    if (error.response?.status === 401 && !error.config?.url?.includes('/auth/login')
        && error.config?.headers.Authorization === `Bearer ${tokenStore.get()}`) {
      tokenStore.clear();
      if (window.location.pathname !== '/login') {
        window.location.assign(errorCode(error) === 'SESSION_ENDED' ? '/login?sessionEnded=1' : '/login?expired=1');
      }
    }
    return Promise.reject(error);
  },
);

interface ErrorBody {
  error?: { code?: string; message?: string; details?: unknown };
  detail?: string;
}

/** The backend's error code (e.g. ACCOUNT_LOCKED), when there is one. */
export function errorCode(e: unknown): string | undefined {
  const body = (e as AxiosError<ErrorBody>).response?.data;
  return body instanceof Blob ? undefined : body?.error?.code;
}

export function activeSessionId(e: unknown): string | undefined {
  if (errorCode(e) !== 'ACTIVE_SESSION') return undefined;
  const details = (e as AxiosError<ErrorBody>).response?.data?.error?.details;
  if (details && typeof details === 'object' && 'session_id' in details && typeof details.session_id === 'string') {
    return details.session_id;
  }
}

/** Turns the backend's error envelope into a readable message (including field-level details). */
export function errorMessage(e: unknown): string {
  const err = e as AxiosError<ErrorBody>;
  const body = err.response?.data;
  if (body instanceof Blob) return 'Request failed';
  const env = body?.error;
  if (env?.message) {
    const det = env.details;
    if (Array.isArray(det) && det.length && typeof det[0] === 'object' && det[0] && 'message' in det[0]) {
      return `${env.message}: ${(det as { field: string; message: string }[])
        .map((d) => `${d.field ? d.field + ' – ' : ''}${d.message}`)
        .join('; ')}`;
    }
    return env.message;
  }
  return body?.detail || err.message || 'Unexpected error';
}

/** Authenticated file download (PDF / Excel). */
export async function download(url: string, filename: string, params?: Record<string, unknown>, open = false) {
  return saveBlob(() => api.get(url, { responseType: 'blob', params }), filename, open);
}

/** Authenticated file download for endpoints that take a JSON body (e.g. an unsaved simulation). */
export async function downloadPost(url: string, body: unknown, filename: string) {
  return saveBlob(() => api.post(url, body, { responseType: 'blob' }), filename, false);
}

async function saveBlob(request: () => Promise<{ data: unknown }>, filename: string, open: boolean) {
  let res;
  try {
    res = await request();
  } catch (e) {
    // A failed blob request carries the JSON error envelope as a Blob: decode it so errorMessage can read it.
    const err = e as AxiosError<unknown>;
    if (err.response?.data instanceof Blob) {
      try {
        err.response.data = JSON.parse(await err.response.data.text());
      } catch {
        /* not JSON: errorMessage falls back to a generic message */
      }
    }
    throw err;
  }
  const blobUrl = URL.createObjectURL(res.data as Blob);
  if (open) {
    window.open(blobUrl, '_blank', 'noopener');
  } else {
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = filename;
    a.click();
  }
  setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
}
