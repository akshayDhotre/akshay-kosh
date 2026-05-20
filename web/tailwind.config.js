/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      fontFamily: {
        sans: ['IBM Plex Sans', 'Noto Sans Devanagari', 'system-ui', 'sans-serif'],
        serif: ['Source Serif 4', 'Noto Sans Devanagari', 'Georgia', 'serif'],
      },
      colors: {
        paper: {
          DEFAULT: '#fbf7ed',
          dark: '#13120f',
        },
        kosh: {
          ink: '#2f2a24',
          muted: '#786f61',
          line: '#e3d8c7',
          indigo: '#384f8f',
          kumkum: '#9f3f2f',
          neem: '#4f7156',
          brass: '#a66f21',
          lotus: '#7a4e86',
        },
      },
    },
  },
  plugins: [
    require('@tailwindcss/typography'),
  ],
}
