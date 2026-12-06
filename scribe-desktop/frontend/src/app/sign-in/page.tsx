'use client';

import { useState } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ArrowLeft, CalendarDays, Loader2, Lock, Video } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { useAuth, type AuthError } from '@/hooks/useAuth';

const BENEFITS = [
  { icon: CalendarDays, text: "Today's and upcoming meetings on your home screen" },
  { icon: Video, text: 'Join a call and start notes in one click' },
  { icon: Lock, text: 'Recordings and transcripts stay on this Mac' },
] as const;

const ERROR_MESSAGES: Partial<Record<AuthError['code'], string>> = {
  not_member: "This Google account isn't a Wusool member.",
  no_server: 'Set the Scribe server in Settings → Scribe Push first.',
  timeout: 'Sign-in timed out. Try again.',
  expired: 'That sign-in link expired. Try again.',
};

const GENERIC_ERROR = "Sign-in didn't finish. Try again.";

export default function SignInPage() {
  const router = useRouter();
  const { signIn } = useAuth();
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSignIn = async () => {
    setWaiting(true);
    setError(null);
    try {
      const user = await signIn();
      toast.success(`Signed in as ${user.name ?? user.email}`);
      router.push('/');
    } catch (raw) {
      const code = (raw as AuthError).code;
      setError(ERROR_MESSAGES[code] ?? GENERIC_ERROR);
    } finally {
      setWaiting(false);
    }
  };

  return (
    <main className="relative flex min-h-screen items-center justify-center bg-background px-6">
      <Link
        href="/"
        className="absolute left-6 top-6 inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ArrowLeft className="size-4" aria-hidden />
        Back
      </Link>

      <div className="w-full max-w-sm animate-fade-in-up motion-reduce:animate-none">
        <Image src="/logo-collapsed.png" alt="" width={44} height={36} className="rounded-xl" priority />
        <h1 className="mt-6 text-2xl font-semibold tracking-tight text-foreground">Sign in to WusoolScribe</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Use your Wusool Google account to bring your calendar into Scribe.
        </p>

        <Button
          onClick={handleSignIn}
          disabled={waiting}
          variant="outline"
          size="lg"
          className="mt-8 h-11 w-full gap-3 px-4"
        >
          {waiting ? <Loader2 className="size-[18px] animate-spin motion-reduce:animate-none" aria-hidden /> : <GoogleMark />}
          {waiting ? 'Waiting for your browser…' : 'Continue with Google'}
        </Button>
        <p role="status" aria-live="polite" className="mt-3 min-h-5 text-sm">
          {error ? (
            <span className="text-destructive">{error}</span>
          ) : waiting ? (
            <span className="text-muted-foreground">Finish signing in in your browser, then come back here.</span>
          ) : null}
        </p>

        <ul className="mt-5 space-y-3">
          {BENEFITS.map(({ icon: Icon, text }) => (
            <li key={text} className="flex items-start gap-3 text-sm text-muted-foreground">
              <Icon className="mt-0.5 size-4 shrink-0 text-foreground" aria-hidden />
              {text}
            </li>
          ))}
        </ul>
      </div>
    </main>
  );
}

function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" className="size-[18px]" aria-hidden>
      <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.76h3.57c2.08-1.92 3.27-4.74 3.27-8.09Z" />
      <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.76c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84A11 11 0 0 0 12 23Z" />
      <path fill="#FBBC05" d="M5.84 14.11A6.6 6.6 0 0 1 5.5 12c0-.73.13-1.44.34-2.11V7.05H2.18A11 11 0 0 0 1 12c0 1.78.43 3.45 1.18 4.95l3.66-2.84Z" />
      <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1A11 11 0 0 0 2.18 7.05l3.66 2.84C6.71 7.31 9.14 5.38 12 5.38Z" />
    </svg>
  );
}
