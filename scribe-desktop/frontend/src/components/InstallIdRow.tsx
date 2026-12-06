'use client';

import { useEffect, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { SettingsRow } from '@/components/settings/SettingsSection';

/** Support asks for this to find a copy of Scribe; it identifies the install, not the person. */
export function InstallIdRow() {
  const [installId, setInstallId] = useState<string | null>(null);

  useEffect(() => {
    invoke<string>('get_install_id')
      .then(setInstallId)
      .catch((error) => console.error('Failed to read the install ID:', error));
  }, []);

  return (
    <SettingsRow
      title="Install ID"
      description={
        <>
          <span className="break-all text-foreground">{installId ?? 'Loading…'}</span>
          <span className="block">Give this to support when you report a problem.</span>
        </>
      }
    />
  );
}
