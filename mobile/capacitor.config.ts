import type { CapacitorConfig } from '@capacitor/cli';
const serverUrl = process.env.ASTRION_SERVER_URL;
if (!serverUrl || !serverUrl.startsWith('https://')) throw new Error('Set ASTRION_SERVER_URL to your deployed HTTPS ASTRION URL.');
const config: CapacitorConfig = {
  appId: 'com.astrion.ai', appName: 'ASTRION AI', webDir: 'www',
  server: { url: serverUrl, cleartext: false, androidScheme: 'https' },
  android: { allowMixedContent: false }
};
export default config;
