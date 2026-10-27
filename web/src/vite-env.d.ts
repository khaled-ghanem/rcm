/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_URL?: string;
  /** Tenant of the dev sign-in (default "demo"); "sandbox" holds the synthetic claims world. */
  readonly VITE_DEV_TENANT?: string;
}
