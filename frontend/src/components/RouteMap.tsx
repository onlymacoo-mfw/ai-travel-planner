import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

export interface MapPoint {
  lat: number;
  lon: number;
  label: string;
  title: string;
  subtitle?: string;
  kind: "stay" | "attraction" | "meal" | "day";
  color?: string;
}

export interface MapRouteLine {
  geometry: [number, number][];
  color: string;
  dashed?: boolean;
}

interface RouteMapProps {
  points: MapPoint[];
  routes: MapRouteLine[];
  tileUrl: string;
  fitKey: string;
}

function makeIcon(point: MapPoint) {
  const isStay = point.kind === "stay";
  const isMeal = point.kind === "meal";
  const color = point.color || (isStay ? "#0f172a" : isMeal ? "#d97706" : "#0f766e");
  const cls = `map-marker-pin ${isStay ? "pin-stay" : isMeal ? "pin-meal" : "pin-spot"}`;
  const icon = L.divIcon({
    className: "map-marker",
    html: `<div class="${cls}" style="background:${color}"><span>${point.label}</span></div>`,
    iconSize: isStay ? [30, 30] : isMeal ? [24, 24] : [28, 28],
    iconAnchor: isStay || isMeal ? [15, 15] : [14, 28],
    popupAnchor: [0, -24],
  });
  return icon;
}

export function RouteMap({ points, routes, tileUrl, fitKey }: RouteMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const tileRef = useRef<L.TileLayer | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, { zoomControl: true, attributionControl: true, minZoom: 3, maxZoom: 19 }).setView([34.2, 108.9], 4);
    mapRef.current = map;
    layerRef.current = L.layerGroup().addTo(map);
    return () => {
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
      tileRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (tileRef.current) {
      map.removeLayer(tileRef.current);
      tileRef.current = null;
    }
    if (tileUrl) {
      tileRef.current = L.tileLayer(tileUrl, {
        attribution: "&copy; OpenStreetMap contributors",
        maxZoom: 19,
      }).addTo(map);
    }
  }, [tileUrl]);

  useEffect(() => {
    const map = mapRef.current;
    const group = layerRef.current;
    if (!map || !group) return;
    group.clearLayers();
    const bounds = L.latLngBounds([]);
    routes.forEach((route) => {
      if (!route.geometry || route.geometry.length < 2) return;
      const latlngs = route.geometry.map((c) => [Number(c[1]), Number(c[0])] as [number, number]).filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b));
      if (latlngs.length < 2) return;
      const line = L.polyline(latlngs, {
        color: route.color, weight: 5, opacity: 0.82, lineCap: "round", lineJoin: "round",
        dashArray: route.dashed ? "8 9" : undefined,
      });
      line.addTo(group);
      latlngs.forEach(([a, b]) => bounds.extend([a, b]));
    });
    points.forEach((p) => {
      if (!Number.isFinite(p.lat) || !Number.isFinite(p.lon)) return;
      const marker = L.marker([p.lat, p.lon], { icon: makeIcon(p), zIndexOffset: p.kind === "stay" ? 500 : p.kind === "attraction" ? 300 : 100 }).addTo(group);
      const popup = document.createElement("div");
      popup.style.minWidth = "150px";
      const title = document.createElement("strong");
      title.textContent = p.title;
      title.style.display = "block";
      popup.appendChild(title);
      if (p.subtitle) {
        const sub = document.createElement("div");
        sub.textContent = p.subtitle;
        sub.style.fontSize = "12px";
        sub.style.color = "#64748b";
        sub.style.marginTop = "2px";
        popup.appendChild(sub);
      }
      marker.bindPopup(popup);
      bounds.extend([p.lat, p.lon]);
    });
    if (bounds.isValid()) {
      map.fitBounds(bounds, { padding: [38, 38], maxZoom: 14 });
    }
  }, [points, routes, fitKey]);

  return <div ref={containerRef} style={{ width: "100%", height: "100%" }} aria-label="行程地图" />;
}
