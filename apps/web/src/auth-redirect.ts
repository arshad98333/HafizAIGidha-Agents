// Entra ID sends the sign-in popup back here; hand the result to the window that opened it.
import { broadcastResponseToMainFrame } from "@azure/msal-browser/redirect-bridge";

broadcastResponseToMainFrame().catch(() => window.close());
