import { Suspense } from 'react';
import { Loading } from '@/components/Common';
import { CompanySheet } from './CompanySheet';
import './company.css';

export const metadata = { title: '公司一页纸' };

// One exported shell; the browser resolves ?id= without generating ticker routes.
export default function CompanyPage() {
  return (
    <Suspense fallback={<Loading label="正在打开公司档案" />}>
      <CompanySheet />
    </Suspense>
  );
}
