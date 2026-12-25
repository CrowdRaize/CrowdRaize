import { BrowserRouter, Route, Routes } from "react-router";
import { DemoBanner } from "./components/DemoBanner";
import { PocApp } from "./pages/PocApp";

function MissingPocRoute() {
  return (
    <div className="min-h-screen bg-main-background flex flex-col">
      <DemoBanner />
      <main className="flex-1 flex items-center justify-center p-6">
        <div className="max-w-md w-full rounded-md border border-outline-variant bg-white p-8 shadow-card text-center space-y-2">
          <h1 className="font-display text-xl font-bold text-deep-navy">
            This demo is not available.
          </h1>
          <p className="text-sm text-on-surface-muted">
            Provide a valid PoC URL to launch an interactive demo.
          </p>
        </div>
      </main>
    </div>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/:pocId" element={<PocApp />} />
        <Route path="/:pocId/:pageKey" element={<PocApp />} />
        <Route path="/:pocId/:pageKey/:recordId" element={<PocApp />} />
        <Route path="*" element={<MissingPocRoute />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
