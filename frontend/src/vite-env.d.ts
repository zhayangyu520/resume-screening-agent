/// <reference types="vite/client" />

/** 前端环境变量类型声明，避免 import.meta.env 访问时类型报错。 */
interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
