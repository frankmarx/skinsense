import { useState } from 'react';
import { useAccount } from '../account/AccountProvider';

/**
 * Whether the breakdown is shown, saved on the account so it follows the user
 * across devices. A change shows at once and switches back if saving fails.
 *
 * Returns { loading, shown, setShown, error }. If the account can't load, the
 * breakdown is shown.
 */
export function useBreakdownSetting() {
  const { account, error: accountError, saveSettings } = useAccount();
  // The choice being saved, or null when the account has the latest one.
  const [pending, setPending] = useState(null);
  const [error, setError] = useState('');

  const setShown = async (next) => {
    if (pending !== null) return;
    setPending(next);
    setError('');
    try {
      await saveSettings({ show_breakdown: next });
    } catch (err) {
      setError(`Couldn't save whether the breakdown shows (${err.message}).`);
    } finally {
      setPending(null);
    }
  };

  return {
    loading: !account && !accountError,
    shown: pending ?? account?.settings.show_breakdown ?? true,
    setShown,
    error,
  };
}
