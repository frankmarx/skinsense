// Base URL of the Chalice API. Shared by the public dashboard and the admin
// chunk so both point at the same backend.
export const apiBaseUrl = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';
