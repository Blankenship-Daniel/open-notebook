import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

// eslint-config-next 16 ships native flat configs (no FlatCompat needed).
// `npm run lint` covers the whole package (next.config.ts, vitest config,
// start-server.js, ...), not just src/; build output is skipped.
const eslintConfig = defineConfig([
  globalIgnores([
    ".next/**",
    "out/**",
    "build/**",
    "node_modules/**",
    "test-results/**",
    "coverage/**",
    "next-env.d.ts",
    "public/playground-libs/**",
  ]),
  ...nextVitals,
  ...nextTs,
  {
    // The React Compiler rules of eslint-plugin-react-hooks 7 stay errors
    // here (upstream turns them into warnings repo-wide). Files that came
    // from upstream and have not been reworked yet are listed one by one, so
    // their hits stay visible as warnings without blocking the lint.
    files: ["src/lib/hooks/use-dismissible-warning.ts"],
    rules: {
      "react-hooks/set-state-in-effect": "warn",
    },
  },
]);

export default eslintConfig;
