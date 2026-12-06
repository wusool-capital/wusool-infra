'use client';

import { useEffect, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { SettingsRow } from '@/components/settings/SettingsSection';

/** Dev builds only: pushes are summarized but file no Attio note. The password stops accidental flips. */
export function SkipAttioSetting() {
  const [skipAttio, setSkipAttio] = useState(false);
  const [pending, setPending] = useState<boolean | null>(null);
  const [password, setPassword] = useState('');
  const [unlocking, setUnlocking] = useState(false);

  useEffect(() => {
    invoke<boolean>('get_skip_attio')
      .then(setSkipAttio)
      .catch((error) => console.error('Failed to read the Attio setting:', error));
  }, []);

  const close = () => {
    setPending(null);
    setPassword('');
  };

  const confirm = async () => {
    if (pending === null) return;
    setUnlocking(true);
    try {
      const enabled = await invoke<boolean>('set_skip_attio', { enabled: pending, password });
      setSkipAttio(enabled);
      toast.success(enabled ? 'Attio writes disabled' : 'Attio writes enabled');
      close();
    } catch (error) {
      toast.error('Could not change setting', {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setUnlocking(false);
    }
  };

  return (
    <>
      <SettingsRow
        title="Don't Store to Attio"
        description="Pushed meetings are still summarized, but no Attio note is created. Needs the developer password to change."
        control={
          <Switch aria-label="Don't store to Attio" checked={skipAttio} onCheckedChange={(checked) => setPending(checked)} />
        }
      />
      <Dialog open={pending !== null} onOpenChange={(open) => !open && close()}>
        <DialogContent className="sm:max-w-[400px]">
          <DialogHeader>
            <DialogTitle>Developer password</DialogTitle>
            <DialogDescription>
              Enter the developer password to {pending ? 'stop' : 'resume'} storing pushed meetings in Attio.
            </DialogDescription>
          </DialogHeader>
          <Input
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && confirm()}
            disabled={unlocking}
            autoFocus
          />
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={close} disabled={unlocking}>
              Cancel
            </Button>
            <Button size="sm" onClick={confirm} disabled={unlocking || !password}>
              {unlocking ? 'Checking...' : 'Confirm'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
