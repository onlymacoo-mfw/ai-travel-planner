import React from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ToastProvider } from "./context/ToastContext";
import { Layout } from "./components/Layout";
import { Login } from "./pages/Login";
import { Dashboard } from "./pages/Dashboard";
import { Planner } from "./pages/Planner";
import { Trips } from "./pages/Trips";
import { TripLayout } from "./pages/TripLayout";
import { TripPlans } from "./pages/TripPlans";
import { TripItinerary } from "./pages/TripItinerary";
import { TripMap } from "./pages/TripMap";
import { TripBudget } from "./pages/TripBudget";
import { Destinations } from "./pages/Destinations";
import { DestinationDetail } from "./pages/DestinationDetail";
import { Hiking } from "./pages/Hiking";
import { Knowledge } from "./pages/Knowledge";
import { Assistant } from "./pages/Assistant";
import { ImageStudio } from "./pages/ImageStudio";
import { Models } from "./pages/Models";
import { Settings } from "./pages/Settings";
import { PublicGuide } from "./pages/PublicGuide";
import { NotFound } from "./pages/NotFound";

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) {
    return (
      <div className="app-loading">
        <div className="loader-ring" />
        <p>正在加载工作台…</p>
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return <>{children}</>;
}

export default function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/s/:token" element={<PublicGuide />} />
            <Route element={<RequireAuth><Layout /></RequireAuth>}>
              <Route index element={<Dashboard />} />
              <Route path="planner" element={<Planner />} />
              <Route path="trips" element={<Trips />} />
              <Route path="trips/:tripId" element={<TripLayout />}>
                <Route index element={<TripPlans />} />
                <Route path="itinerary" element={<TripItinerary />} />
                <Route path="map" element={<TripMap />} />
                <Route path="budget" element={<TripBudget />} />
              </Route>
              <Route path="destinations" element={<Destinations />} />
              <Route path="destinations/:destinationId" element={<DestinationDetail />} />
              <Route path="hiking" element={<Hiking />} />
              <Route path="knowledge" element={<Knowledge />} />
              <Route path="assistant" element={<Assistant />} />
              <Route path="images" element={<ImageStudio />} />
              <Route path="models" element={<Models />} />
              <Route path="settings" element={<Settings />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Routes>
        </AuthProvider>
      </ToastProvider>
    </BrowserRouter>
  );
}
