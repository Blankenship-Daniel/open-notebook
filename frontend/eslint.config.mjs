import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

// eslint-config-next 16 ships native flat configs (no FlatCompat needed).
// `npm run lint` covers the whole package (next.config.ts, vitest config,
// start-server.js, ...), not just src/; build output is skipped.
const eslintConfig = defineConfig([
  globalIgnores([".next/**", "node_modules/**", "test-results/**", "coverage/**", "next-env.d.ts"]),
  ...nextVitals,
  ...nextTs,
  {
    // eslint-plugin-react-hooks 7 (bundled with eslint-config-next 16) adds
    // React Compiler diagnostics that the codebase predates: ~35 effects
    // call setState synchronously (derive-state-from-props / reset-on-open
    // patterns). They are real cleanup candidates but not bugs, so they are
    // reported as warnings until each site is migrated - new code should
    // not add to the count.
    rules: {
      "react-hooks/set-state-in-effect": "warn",
      "react-hooks/use-memo": "warn",
      "react-hooks/immutability": "warn",
      "react-hooks/preserve-manual-memoization": "warn",
    },
  },
]);

export default eslintConfig;
