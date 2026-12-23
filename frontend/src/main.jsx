import { StrictMode } from "react"; // React helper to catch unsafe patterns in dev mode
import { createRoot } from "react-dom/client"; // React 19 DOM renderer
import App from "./App.jsx"; // Root TracePilot SRE dashboard component
import "./index.css"; // Global dashboard styles

// Mount the React app inside <div id="root"> in index.html
createRoot(document.getElementById("root")).render(
  <StrictMode>
    <App />
  </StrictMode>
);
