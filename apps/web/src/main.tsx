import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";
import { router } from "@/app/router";
import "@/index.css";

const root = document.getElementById("root")!;

// `VITE_MOCK=true npm run dev` serves fixture data instead of calling the backend (see src/mock).
if (import.meta.env.DEV && import.meta.env.VITE_MOCK === "true") {
  const { installMockApi } = await import("./mock");
  installMockApi();
}

// The earlier mock-data design previews stay available in development only, loaded on demand so their global CSS
// never reaches the real app.
if (import.meta.env.DEV && window.location.pathname.startsWith("/preview")) {
  void import("./preview").then((m) => m.mountPreview(root));
} else {
  createRoot(root).render(
    <StrictMode>
      <RouterProvider router={router()} />
    </StrictMode>,
  );
}
