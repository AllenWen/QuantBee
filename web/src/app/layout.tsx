import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { Header } from '@/components/Header';
import '@fontsource-variable/inter';
import '@fontsource-variable/noto-sans-sc';
import './globals.css';

export const metadata: Metadata = {
  title: { default: '低估公司雷达 · QuantBee 量化蜂', template: '%s · QuantBee 量化蜂' },
  icons: { icon: "/quantbee.svg" },
  description: '从公司披露与现金流出发，观察沪深 A 股与港股通公司的估值和经营变化。',
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <Header />
        <main className="shell main-area">{children}</main>
        <footer className="shell site-footer">
          <span>© QuantBee 量化蜂</span>
          <span>仅供研究，估值基于假设，不构成投资建议。</span>
        </footer>
      </body>
    </html>
  );
}
