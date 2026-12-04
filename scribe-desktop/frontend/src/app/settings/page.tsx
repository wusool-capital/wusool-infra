'use client';

import React, { useState, useEffect, useLayoutEffect, useRef } from 'react';
import { Settings2, Mic, Database as DatabaseIcon, Send, FlaskConical, CalendarDays } from 'lucide-react';
import { invoke } from '@tauri-apps/api/core';
import { motion } from 'framer-motion';
import { TranscriptSettings } from '@/components/TranscriptSettings';
import { RecordingSettings } from '@/components/RecordingSettings';
import { PreferenceSettings } from '@/components/PreferenceSettings';
import { PushDestinationSettings } from '@/components/PushDestinationSettings';
import { BetaSettings } from '@/components/BetaSettings';
import { CalendarSettings } from '@/components/settings/CalendarSettings';
import { useConfig } from '@/contexts/ConfigContext';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { ScrollArea } from '@/components/ui/scroll-area';

// Tabs configuration (constant). No local-summary tab: summaries are
// generated server-side by Scribe after a push, not by a local LLM.
const TABS = [
  { value: 'general', label: 'General', icon: Settings2 },
  { value: 'recording', label: 'Recordings', icon: Mic },
  { value: 'calendar', label: 'Calendar', icon: CalendarDays },
  { value: 'Transcriptionmodels', label: 'Transcription', icon: DatabaseIcon },
  { value: 'push', label: 'Scribe Push', icon: Send },
  { value: 'beta', label: 'Beta', icon: FlaskConical }
] as const;

// One gap under the tabs, and a measure that keeps each switch close to its label.
const TAB_CONTENT = "mt-6 max-w-3xl";

export default function SettingsPage() {
  const { transcriptModelConfig, setTranscriptModelConfig } = useConfig();

  // Animation state for tabs
  const [activeTab, setActiveTab] = useState('general');

  // Lets other screens link straight to a tab, e.g. /settings?tab=recording.
  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get('tab');
    if (requested && TABS.some((tab) => tab.value === requested)) setActiveTab(requested);
  }, []);
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const [underlineStyle, setUnderlineStyle] = useState({ left: 0, width: 0 });

  // Load saved transcript configuration on mount
  useEffect(() => {
    const loadTranscriptConfig = async () => {
      try {
        const config = await invoke('api_get_transcript_config') as any;
        if (config) {
          console.log('Loaded saved transcript config:', config);
          setTranscriptModelConfig({
            provider: config.provider || 'localWhisper',
            model: config.model || 'large-v3',
            apiKey: config.apiKey || null
          });
        }
      } catch (error) {
        console.error('Failed to load transcript config:', error);
      }
    };
    loadTranscriptConfig();
  }, [setTranscriptModelConfig]);

  // Update underline position when the active tab changes, and when tabs resize with the window.
  useLayoutEffect(() => {
    const activeIndex = TABS.findIndex(tab => tab.value === activeTab);
    const activeTabElement = tabRefs.current[activeIndex];
    if (!activeTabElement) return;

    const measure = () => {
      const { offsetLeft, offsetWidth } = activeTabElement;
      setUnderlineStyle({ left: offsetLeft, width: offsetWidth });
    };
    measure();
    const list = activeTabElement.parentElement;
    if (!list) return;
    const observer = new ResizeObserver(measure);
    observer.observe(list);
    return () => observer.disconnect();
  }, [activeTab]);

  return (
    <div className="h-screen bg-muted flex flex-col">
      {/* Fixed Header */}
      <div className="sticky top-0 z-10 bg-muted border-b border-border ">
        <div className="px-8 py-5">
          <div className="flex items-center gap-4">
            <h1 className="text-2xl font-semibold text-foreground">Settings</h1>
          </div>
        </div>
      </div>

      {/* Scrollable Content */}
      <ScrollArea className="flex-1 min-h-0">
        <div className="p-8 pt-3">
          {/* Tabs */}
          <Tabs value={activeTab} onValueChange={setActiveTab}>
            <TabsList className="settings-tabs bg-transparent relative w-full justify-start overflow-x-auto [scrollbar-width:none] rounded-none border-b border-border p-0 h-auto">
              {TABS.map((tab, index) => {
                const Icon = tab.icon;
                return (
                  <TabsTrigger
                    key={tab.value}
                    value={tab.value}
                    ref={el => { tabRefs.current[index] = el }}
                    className="settings-tab flex shrink-0 items-center gap-2 px-6 py-4 bg-transparent rounded-none border-0 data-[state=active]:bg-transparent data-[state=active]:text-foreground data-[state=active]:shadow-none text-muted-foreground hover:text-foreground relative z-10"
                  >
                    <Icon className="w-4 h-4" />
                    {tab.label}
                  </TabsTrigger>
                );
              })}

              <motion.div
                className="absolute bottom-0 z-20 h-0.5 bg-foreground"
                layoutId="underline"
                style={{ left: underlineStyle.left, width: underlineStyle.width }}
                transition={{ type: 'spring', stiffness: 400, damping: 40 }}
              />
            </TabsList>

            <TabsContent value="general" className={TAB_CONTENT}>
              <PreferenceSettings />
            </TabsContent>
            <TabsContent value="recording" className={TAB_CONTENT}>
              <RecordingSettings />
            </TabsContent>
            <TabsContent value="calendar" className={TAB_CONTENT}>
              <CalendarSettings />
            </TabsContent>
            <TabsContent value="Transcriptionmodels" className={TAB_CONTENT}>
              <TranscriptSettings
                transcriptModelConfig={transcriptModelConfig}
                setTranscriptModelConfig={setTranscriptModelConfig}
              />
            </TabsContent>
            <TabsContent value="push" className={TAB_CONTENT}>
              <PushDestinationSettings />
            </TabsContent>
            <TabsContent value="beta" className={TAB_CONTENT}>
              <BetaSettings />
            </TabsContent>
          </Tabs>
        </div>
      </ScrollArea>
    </div>
  );
};
