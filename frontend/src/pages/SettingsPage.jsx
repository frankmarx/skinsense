import React, { useState } from 'react';
import { useAccount } from '../account/AccountProvider';
import { AccountLayout } from '../components/account/AccountLayout';
import { FormMessage } from '../components/forms/FormMessage';
import { ToggleSwitch } from '../components/ToggleSwitch';
import { useTheme } from '../theme/ThemeProvider';

/**
 * /settings: choices saved on the account, so they follow the user across
 * devices. Night mode changes at once and switches back if saving fails.
 */
export function SettingsPage() {
  const { account, error: loadError, saveSettings } = useAccount();
  const { nightMode, setNightMode } = useTheme();
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');

  const changeNightMode = async (next) => {
    if (saving) return;
    setSaving(true);
    setSaveError('');
    setNightMode(next);
    try {
      await saveSettings({ night_mode: next });
    } catch (err) {
      setNightMode(!next);
      setSaveError(`Couldn't save night mode (${err.message}).`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <AccountLayout eyebrow="Settings" showBrand={false} wide>
      <section className="panel">
        <div className="setting-row">
          <span id="night-mode-label">Night mode</span>
          <ToggleSwitch
            checked={nightMode}
            onChange={changeNightMode}
            disabled={!account}
            labelledBy="night-mode-label"
          />
        </div>
        <FormMessage error={saveError || loadError} />
      </section>
    </AccountLayout>
  );
}
