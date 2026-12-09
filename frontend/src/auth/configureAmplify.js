import { Amplify } from 'aws-amplify';
import { apiBaseUrl } from '../api/apiBaseUrl';

let configured = null;

/**
 * Fetches the Cognito IDs from the public GET /config route and configures
 * Amplify once. Concurrent and repeat calls share the same promise; a failed
 * attempt is forgotten so the caller can retry.
 *
 * No Cognito IDs are built into the frontend: they come from the backend at
 * runtime, per stage.
 */
export function configureAmplify() {
  if (!configured) {
    configured = (async () => {
      const response = await fetch(`${apiBaseUrl}/config`);
      if (!response.ok) {
        throw new Error(`GET /config failed with status ${response.status}`);
      }
      const { cognito_user_pool_id: userPoolId, cognito_client_id: userPoolClientId } =
        await response.json();
      if (!userPoolId || !userPoolClientId) {
        throw new Error('GET /config returned no Cognito user pool or client ID');
      }
      Amplify.configure({ Auth: { Cognito: { userPoolId, userPoolClientId } } });
    })().catch((err) => {
      configured = null;
      throw err;
    });
  }
  return configured;
}
