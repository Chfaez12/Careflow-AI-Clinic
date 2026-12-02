import { DM_Sans, Manrope } from 'next/font/google';
import './globals.css';
import './responsive.css';
import './theme.css';

// The CSS always named these two families, but they were never loaded, so the
// browser fell back to a system font. next/font self-hosts them at build time.
const body = DM_Sans({ subsets: ['latin'], variable: '--font-body', display: 'swap' });
const display = Manrope({ subsets: ['latin'], variable: '--font-display', display: 'swap' });

export const metadata = {
  title: 'CareFlow',
  description: 'A calm, connected workspace for clinic teams and patients.',
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" data-theme="dark" className={`${body.variable} ${display.variable}`}>
      <body>{children}</body>
    </html>
  );
}
