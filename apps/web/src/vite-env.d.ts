/// <reference types="vite/client" />
interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string;
  readonly VITE_MOCK?: string;
  readonly VITE_WS_BASE_URL?: string;
  /** Public OAuth client ids (not secrets). Only needed when the provider runs in real mode. */
  readonly VITE_GOOGLE_CLIENT_ID?: string;
  readonly VITE_LINKEDIN_CLIENT_ID?: string;
}
