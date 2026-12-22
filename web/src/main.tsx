import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Route, Routes } from "react-router-dom";
import StartPage from "./pages/StartPage";
import ReportPage from "./pages/ReportPage";
import "./styles.css";

function App() {
  return (
    <>
      <header className="topbar">
        <Link to="/" className="brand">Delta Lite</Link>
        <span className="topnote">Public pages only</span>
      </header>
      <Routes>
        <Route path="/" element={<StartPage />} />
        <Route path="/audits/:id" element={<ReportPage />} />
      </Routes>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
