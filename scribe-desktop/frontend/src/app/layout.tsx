'use client'

// Bundle Sonner's base styles as a stylesheet; packaged WebViews cannot rely
// on the library's runtime inline-style injection.
import 'sonner/dist/styles.css'
import './globals.css'
import { Inter } from 'next/font/google'
import Sidebar from '@/components/Sidebar'
import { SidebarProvider } from '@/components/Sidebar/SidebarProvider'
import MainContent from '@/components/MainContent'
import { Toaster, toast } from 'sonner'
import { useState, useEffect, useCallback } from 'react'
import { usePathname, useRouter } from 'next/navigation'
import { listen } from '@tauri-apps/api/event'
import { invoke } from '@tauri-apps/api/core'
import { setPendingMeetingTitle } from '@/lib/meetingTitle'
import { useAuth } from '@/hooks/useAuth'
import { SignInScreen } from '@/components/auth/SignInScreen'
import { TooltipProvider } from '@/components/ui/tooltip'
import { RecordingStateProvider } from '@/contexts/RecordingStateContext'
import { TranscriptProvider } from '@/contexts/TranscriptContext'
import { ConfigProvider, useConfig } from '@/contexts/ConfigContext'
import { ThemeProvider, useTheme } from '@/contexts/ThemeContext'
import { OnboardingProvider } from '@/contexts/OnboardingContext'
import { OnboardingFlow } from '@/components/onboarding'
import { DownloadProgressToastProvider } from '@/components/shared/DownloadProgressToast'
import { UpdateCheckProvider } from '@/components/UpdateCheckProvider'
import { RecordingPostProcessingProvider } from '@/contexts/RecordingPostProcessingProvider'
import { ImportAudioDialog } from '@/components/ImportAudio'
import { ImportDialogProvider } from '@/contexts/ImportDialogContext'


// Inter, matching www.wusoolcapital.com's own brand font (its Webflow
// project defines --_wusool-capital-brand---font-body/heading: Inter,
// loaded at the same 100-900 weight range used there).
const inter = Inter({
  subsets: ['latin'],
  weight: ['100', '200', '300', '400', '500', '600', '700', '800', '900'],
  variable: '--font-inter',
})

// Module-level component — stable reference across RootLayout re-renders.
// Defined here (not inside RootLayout) so React never sees a new function type
// on re-render, which would cause unmount/remount and break initialization logic.
function ConditionalImportDialog({
  showImportDialog,
  handleImportDialogClose,
  importFilePath,
}: {
  showImportDialog: boolean;
  handleImportDialogClose: (open: boolean) => void;
  importFilePath: string | null;
}) {
  const { betaFeatures } = useConfig();

  // Only mount ImportAudioDialog (and its hooks/listeners) when feature is enabled
  if (!betaFeatures.importAndRetranscribe) {
    return null;
  }

  return (
    <ImportAudioDialog
      open={showImportDialog}
      onOpenChange={handleImportDialogClose}
      preselectedFile={importFilePath}
    />
  );
}

// Module-level component so the sonner Toaster follows the active theme
// without forcing RootLayout itself to re-render on every theme change.
function ThemedToaster() {
  const { theme } = useTheme();
  return (
    <Toaster
      theme={theme}
      position="bottom-right"
      closeButton
      toastOptions={{
        classNames: {
          toast:
            'group toast !bg-card !text-card-foreground !border !border-border !shadow-lg !rounded-xl',
          title: '!text-foreground !font-medium',
          description: '!text-muted-foreground',
          actionButton: '!bg-primary !text-primary-foreground',
          cancelButton: '!bg-muted !text-muted-foreground',
          closeButton:
            '!bg-card !border-border !text-muted-foreground hover:!text-foreground',
          success: '!border-l-2 !border-l-success [&_[data-icon]]:!text-success',
          error: '!border-l-2 !border-l-destructive [&_[data-icon]]:!text-destructive',
          warning: '!border-l-2 !border-l-warning [&_[data-icon]]:!text-warning',
          info: '!border-l-2 !border-l-info [&_[data-icon]]:!text-info',
        },
      }}
    />
  );
}

// export { metadata } from './metadata'

export default function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  const pathname = usePathname()
  const router = useRouter()
  const isPopupWindow =
    pathname === '/meeting-popup' ||
    pathname === '/recording-pill' ||
    pathname === '/notepad' ||
    pathname === '/tray-panel'
  // Full-window screens keep the app's providers but drop the sidebar.
  const isFullWindowScreen = pathname === '/sign-in'
  // Everything in Scribe needs a signed-in person, so sign-in comes before onboarding.
  const { state: auth } = useAuth()

  const [showOnboarding, setShowOnboarding] = useState(false)
  const [onboardingCompleted, setOnboardingCompleted] = useState(false)

  // Import audio state
  const [showImportDialog, setShowImportDialog] = useState(false)
  const [importFilePath, setImportFilePath] = useState<string | null>(null)

  // Like a native app, Cmd/Ctrl+A only selects inside a text field, never the whole window.
  useEffect(() => {
    const guardSelectAll = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== 'a' || !(event.metaKey || event.ctrlKey)) return;
      const target = document.activeElement;
      const editable =
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        (target instanceof HTMLElement && target.isContentEditable);
      if (!editable) event.preventDefault();
    };
    window.addEventListener('keydown', guardSelectAll);
    return () => window.removeEventListener('keydown', guardSelectAll);
  }, []);

  useEffect(() => {
    // Check onboarding status first
    invoke<{ completed: boolean } | null>('get_onboarding_status')
      .then((status) => {
        const isComplete = status?.completed ?? false
        setOnboardingCompleted(isComplete)

        if (!isComplete) {
          console.log('[Layout] Onboarding not completed, showing onboarding flow')
          setShowOnboarding(true)
        } else {
          console.log('[Layout] Onboarding completed, showing main app')
        }
      })
      .catch((error) => {
        console.error('[Layout] Failed to check onboarding status:', error)
        // Default to showing onboarding if we can't check
        setShowOnboarding(true)
        setOnboardingCompleted(false)
      })
  }, [])

  // Disable context menu in production
  useEffect(() => {
    if (process.env.NODE_ENV === 'production') {
      const handleContextMenu = (e: MouseEvent) => e.preventDefault();
      document.addEventListener('contextmenu', handleContextMenu);
      return () => document.removeEventListener('contextmenu', handleContextMenu);
    }
  }, []);
  useEffect(() => {
    // Listen for tray recording toggle request
    const unlisten = listen('request-recording-toggle', () => {
      console.log('[Layout] Received request-recording-toggle from tray');

      if (showOnboarding) {
        toast.error("Please complete setup first", {
          description: "You need to finish onboarding before you can start recording."
        });
      } else {
        // If in main app, forward to useRecordingStart via window event
        console.log('[Layout] Forwarding to start-recording-from-sidebar');
        window.dispatchEvent(new CustomEvent('start-recording-from-sidebar'));
      }
    });

    return () => {
      unlisten.then(fn => fn());
    };
  }, [showOnboarding]);

  // The menu-bar panel asks for notes named after a calendar meeting.
  useEffect(() => {
    if (isPopupWindow) return;
    const unlisten = listen<string>('tray-start-notes', ({ payload: title }) => {
      if (showOnboarding) {
        toast.error('Please complete setup first', {
          description: 'You need to finish onboarding before you can start recording.',
        });
        return;
      }
      setPendingMeetingTitle(title);
      if (pathname === '/') {
        window.dispatchEvent(new CustomEvent('start-recording-from-sidebar'));
      } else {
        // Client-side navigation keeps the pending title in memory for the recorder.
        sessionStorage.setItem('autoStartRecording', 'true');
        router.push('/');
      }
    });
    return () => {
      unlisten.then((fn) => fn());
    };
  }, [isPopupWindow, showOnboarding, pathname, router]);

  // Handle import dialog close
  const handleImportDialogClose = useCallback((open: boolean) => {
    setShowImportDialog(open);
    if (!open) {
      setImportFilePath(null);
    }
  }, []);

  // Handler for ImportDialogProvider - opens import dialog from any child component
  const handleOpenImportDialog = useCallback((filePath?: string | null) => {
    setImportFilePath(filePath ?? null);
    setShowImportDialog(true);
  }, []);

  const handleOnboardingComplete = () => {
    console.log('[Layout] Onboarding completed, reloading app')
    setShowOnboarding(false)
    setOnboardingCompleted(true)
    // Optionally reload the window to ensure all state is fresh
    window.location.reload()
  }

  return (
    <html lang="en">
      <head>
        {/* Applied before paint to avoid a dark-mode flash -- light is the default. */}
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem('wusoolscribe-theme');document.documentElement.classList.toggle('dark', t === 'dark');}catch(e){}})();`,
          }}
        />
      </head>
      <body
        className={`${inter.variable} font-sans antialiased`}
        style={isPopupWindow ? { background: 'transparent' } : undefined}
      >
        {isPopupWindow ? (
          children
        ) : (
        <ThemeProvider>
          <RecordingStateProvider>
            <TranscriptProvider>
              <ConfigProvider>
                <OnboardingProvider>
                  <UpdateCheckProvider>
                    <SidebarProvider>
                      <TooltipProvider>
                        <RecordingPostProcessingProvider>
                          <ImportDialogProvider onOpen={handleOpenImportDialog}>
                            {/* Download progress toast provider - listens for background downloads */}
                            <DownloadProgressToastProvider />

                            {/* Sign-in, then onboarding, then the app */}
                            {auth.status === 'loading' ? null : auth.status === 'signed_out' ? (
                              <SignInScreen />
                            ) : showOnboarding ? (
                              <OnboardingFlow onComplete={handleOnboardingComplete} />
                            ) : isFullWindowScreen ? (
                              children
                            ) : (
                              <div className="flex h-screen">
                                <Sidebar />
                                <MainContent>{children}</MainContent>
                              </div>
                            )}
                            {/* Import audio dialog */}
                            <ConditionalImportDialog
                              showImportDialog={showImportDialog}
                              handleImportDialogClose={handleImportDialogClose}
                              importFilePath={importFilePath}
                            />
                          </ImportDialogProvider>
                        </RecordingPostProcessingProvider>
                      </TooltipProvider>
                    </SidebarProvider>
                  </UpdateCheckProvider>
                </OnboardingProvider>
              </ConfigProvider>
            </TranscriptProvider>
          </RecordingStateProvider>

        <ThemedToaster />
        </ThemeProvider>
        )}
      </body>
    </html>
  )
}
