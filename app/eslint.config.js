import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

export default defineConfig([
  globalIgnores([
    'dist',
    'src/components/AuthGuard.tsx',
    'src/components/Pagination.tsx',
    'src/components/ui/**',
    'src/hooks/**',
    'src/layouts/DashboardLayout.tsx',
    'src/pages/Dashboard.tsx',
    'src/pages/Login.tsx',
    'src/pages/Settings.tsx',
    'src/pages/{agent,analytics,conversation,knowledge,model,prompt,system,tool}/**',
    'src/services/api/**',
    'src/services/mock/**',
    'src/services/types/**',
    'src/services/{agent,analytics,auth,conversation,dashboard,knowledge,model,prompt,system,tool}.ts',
  ]),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2020,
      globals: globals.browser,
    },
  },
])
