'use client';

import { useRouter } from 'next/navigation';
import { SignInScreen } from '@/components/auth/SignInScreen';

export default function SignInPage() {
  const router = useRouter();
  return <SignInScreen onSignedIn={() => router.push('/')} />;
}
