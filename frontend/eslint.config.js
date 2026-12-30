import js from "@eslint/js";
import boundaries from "@boundaries/eslint-plugin";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import globals from "globals";
import tseslint from "typescript-eslint";

const layerRules = [
  ["app", ["pages", "widgets", "features", "entities", "shared"]],
  ["pages", ["widgets", "features", "entities", "shared"]],
  ["widgets", ["features", "entities", "shared"]],
  ["features", ["entities", "shared"]],
  ["entities", ["shared"]],
  ["shared", ["shared"]],
].map(([from, allowed]) => ({
  from: { element: { type: from } },
  allow: { to: { element: { types: { anyOf: allowed } } } },
}));

export default tseslint.config(
  {
    ignores: [
      "dist/**",
      "coverage/**",
      "node_modules/**",
      "openapi-ts-error-*.log",
      // 실패한 Playwright 실행이 여기에 trace viewer vendor JS를 통째로 떨군다. gitignore에는
      // 있지만 ESLint는 무시 목록이 따로라, 한 번 실패한 뒤 `npm run lint`가 남의 번들에서 나온
      // 오류 수천 건으로 깨졌다. 산출물이지 우리 소스가 아니다.
      "playwright-report/**",
      "test-results/**",
    ],
  },
  { ...js.configs.recommended, files: ["**/*.js"] },
  ...tseslint.configs.recommended,
  {
    files: ["src/**/*.{ts,tsx}"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: globals.browser,
    },
    plugins: {
      boundaries,
      "react-hooks": reactHooks,
      "react-refresh": reactRefresh,
    },
    settings: {
      "import/resolver": {
        typescript: {
          project: "./tsconfig.json",
        },
      },
      "boundaries/include": ["src/**/*"],
      "boundaries/elements": [
        { type: "app", pattern: "src/app", partialMatch: false },
        {
          type: "pages",
          pattern: "src/pages/*",
          partialMatch: false,
          capture: ["slice"],
        },
        {
          type: "widgets",
          pattern: "src/widgets/*",
          partialMatch: false,
          capture: ["slice"],
        },
        {
          type: "features",
          pattern: "src/features/*",
          partialMatch: false,
          capture: ["slice"],
        },
        {
          type: "entities",
          pattern: "src/entities/*",
          partialMatch: false,
          capture: ["slice"],
        },
        {
          type: "shared",
          pattern: "src/shared/*",
          partialMatch: false,
          capture: ["slice"],
        },
      ],
    },
    rules: {
      ...reactHooks.configs.flat.recommended.rules,
      ...reactRefresh.configs.vite.rules,
      "boundaries/dependencies": [
        "error",
        {
          default: "disallow",
          policies: layerRules,
        },
      ],
      "boundaries/no-unknown-dependencies": "error",
    },
  },
  {
    // 사용자 동작의 수용 기준은 e2e 가 소유한다(docs/development/testing.md). 건너뛴 테스트는 게이트를
    // 초록으로 둔 채 그 기준을 없앤다. opt-in 실데이터 spec 은 환경이 없을 때 스스로 건너뛰므로 뺀다.
    files: ["e2e/**/*.spec.ts"],
    ignores: ["e2e/**/*.real-equity.spec.ts"],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          selector:
            "CallExpression[callee.object.name='test'][callee.property.name=/^(skip|fixme|fail)$/]",
          message:
            "릴리스 게이트 e2e 에 test.skip · test.fixme · test.fail 을 남기지 않는다. 테스트를 고치거나 지운다.",
        },
        {
          selector:
            "CallExpression[callee.object.object.name='test'][callee.object.property.name='describe'][callee.property.name=/^(skip|fixme)$/]",
          message:
            "릴리스 게이트 e2e 에 test.describe.skip · test.describe.fixme 를 남기지 않는다. 테스트를 고치거나 지운다.",
        },
      ],
    },
  },
  {
    files: ["src/shared/api/generated/**/*.{ts,tsx}"],
    rules: {
      "@typescript-eslint/no-explicit-any": "off",
      "boundaries/no-unknown-dependencies": "off",
    },
  },
);
