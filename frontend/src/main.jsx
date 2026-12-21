import "./ui/tokens.css";
import "./ui/base.css";
import "./ui/form-controls.css";
import "./ui/components/button.css";
import "./ui/components/card.css";
import "./ui/components/header.css";
import "./ui/components/table.css";
import "./styles.css";
import "./features/articles/articleDetailMutationPolicy.css";
import "./features/settings/settingsMobile.css";
import "./ui/typography.css";
import "./ui/theme.css";
import "./textColorPolicy.css";
import "./app/nativeIosSafeArea.css";

import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import { initializePrimaryColorPreference } from './ui/primaryColorPreference.js'
import { initializeFontScalePreference } from './ui/fontScalePreference.js'
import { installNativeIosApiTransport } from './lib/nativeIosApiTransport.js'

// Install the technical transport before any API-using UI initialization.
installNativeIosApiTransport()

// Enable edge-to-edge safe-area values only in the native iOS WebView.
if (window.Capacitor?.isNativePlatform?.() && window.Capacitor?.getPlatform?.() === "ios") {
  document.documentElement.dataset.nativeIos = "true"
  document.querySelector('meta[name="viewport"]')?.setAttribute("content", "width=device-width, initial-scale=1.0, viewport-fit=cover")
}

initializePrimaryColorPreference()
initializeFontScalePreference()

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
)


if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {})
  })
}
