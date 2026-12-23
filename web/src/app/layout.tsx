import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { Release } from '@/components/Desk';
import '@fontsource-variable/inter';
import '@fontsource-variable/noto-sans-sc';
import './globals.css';
import './desk.css';

export const metadata: Metadata = {
  title: { default: '公司研究台 · QuantBee 量化蜂', template: '%s · QuantBee 量化蜂' },
  icons: { icon: "/quantbee.svg" },
  description: '从原始披露理解公司怎样赚钱、优势能否持续，以及现价给普通股股东留下的余地。',
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <Release>{children}</Release>
        <footer className="shell site-footer">
          <span>© QuantBee 量化蜂</span>
          <span>仅供研究，估值基于假设，不构成投资建议。</span>
        </footer>
      </body>
    </html>
  );
}
