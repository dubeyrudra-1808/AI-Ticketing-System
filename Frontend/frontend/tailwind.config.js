// The values live in src/index.css as CSS variables, once for light and once for dark.
const token = (name) => `rgb(var(--${name}) / <alpha-value>)`

/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    colors: {
      transparent: 'transparent',
      current: 'currentColor',
      plane: token('plane'),
      surface: token('surface'),
      sunken: token('sunken'),
      line: token('line'),
      strong: token('strong'),
      ink: token('ink'),
      ink2: token('ink2'),
      bar: { DEFAULT: token('bar'), ink: token('bar-ink'), dim: token('bar-dim') },
      accent: { DEFAULT: token('accent'), ink: token('accent-ink'), soft: token('accent-soft') },
      note: { DEFAULT: token('note'), line: token('note-line'), ink: token('note-ink') },
      good: token('good'),
      warn: token('warn'),
      bad: { DEFAULT: token('bad'), soft: token('bad-soft') },
      created: token('created'),
      resolved: token('resolved'),
    },
    fontFamily: {
      sans: ['system-ui', '-apple-system', '"Segoe UI"', 'Roboto', '"Helvetica Neue"', 'sans-serif'],
      mono: ['ui-monospace', '"Cascadia Mono"', '"SF Mono"', 'Menlo', 'Consolas', 'monospace'],
    },
    fontSize: {
      xs: ['12px', '16px'],
      sm: ['13px', '18px'],
      base: ['14px', '21px'],
      md: ['16px', '24px'],
      lg: ['20px', '26px'],
      xl: ['28px', '34px'],
      '2xl': ['48px', '52px'],
    },
    borderRadius: { none: '0', DEFAULT: '4px', full: '9999px' },
  },
}
