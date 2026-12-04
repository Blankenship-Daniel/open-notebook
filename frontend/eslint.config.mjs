import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

// eslint-config-next 16 ships native flat configs (no FlatCompat needed).
// `npm run lint` covers the whole package (next.config.ts, vitest config,
// start-server.js, ...), not just src/; build output is skipped.
const eslintConfig = defineConfig([
  globalIgnores([".next/**", "node_modules/**", "test-results/**", "coverage/**", "next-env.d.ts", "public/playground-libs/**"]),
  ...nextVitals,
  ...nextTs,
]);

export default eslintConfig;
