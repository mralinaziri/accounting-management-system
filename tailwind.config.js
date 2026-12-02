/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Vazirmatn', 'Tahoma', 'system-ui', 'sans-serif'],
      },
      colors: {
        brand: {
          50: '#effcf9',
          100: '#d5f5ee',
          200: '#aeeae0',
          300: '#7ad8cb',
          400: '#45bdb1',
          500: '#27a196',
          600: '#1b827a',
          700: '#0f766e',
          800: '#115e59',
          900: '#134e4a',
        },
        canvas: '#f7f6f3',
      },
      boxShadow: {
        card: '0 1px 2px rgba(15, 23, 42, 0.04), 0 8px 24px -16px rgba(15, 23, 42, 0.18)',
      },
    },
  },
  plugins: [],
}
