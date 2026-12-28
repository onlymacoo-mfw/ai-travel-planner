export interface User {
  id: number;
  username: string;
  display_name: string;
  role: "admin" | "member";
  is_active: boolean;
  created_at?: string;
}

export interface PlanItem {
  id: string;
  type: "attraction" | "meal" | "transport" | "rest";
  title: string;
  time?: string;
  end_time?: string;
  duration_min?: number;
  cost?: number;
  lat?: number;
  lon?: number;
  note?: string;
  notes?: string;
  meal?: "breakfast" | "lunch" | "dinner";
  label?: string;
  slot?: "day" | "evening";
  poi_id?: number | null;
  food_id?: number | null;
  indoor?: boolean;
  booking_required?: boolean;
  booking_note?: string;
  highlights?: string;
  issues?: string;
  tags?: string[];
  address?: string;
  category?: string;
  source_name?: string;
  source_url?: string;
  source_tier?: number;
  credibility?: string;
  open_hours?: string;
  ticket_price?: string;
  mode?: string;
  mode_label?: string;
  distance_km?: number;
  source?: string;
  from_title?: string;
  to_title?: string;
  crowd_level?: number;
  is_custom?: boolean;
  forced_change?: boolean;
  area?: string;
  kind?: string;
  hiking_route_id?: number;
  hiking_slug?: string;
  hiking_distance_km?: number;
  hiking_elevation_gain_m?: number | null;
  hiking_duration_hours?: number;
  hiking_suggested_days?: number;
  hiking_difficulty?: string;
  hiking_difficulty_label?: string;
  hiking_rating?: number;
  hiking_popularity?: number;
  hiking_warnings?: string;
  hiking_tips?: string;
  hiking_start_name?: string;
}

export interface DayWeather {
  weather: string;
  icon?: string;
  temp_max?: number | null;
  temp_min?: number | null;
  precipitation_probability?: number | null;
  advice?: string;
  alerts?: { type: string; level: string; message: string }[];
  source?: string;
}

export interface DayAlternative {
  poi_id: number;
  name: string;
  category?: string;
  indoor?: boolean;
  cost?: number;
  duration_min?: number;
  reason?: string;
  lat?: number;
  lon?: number;
}

export interface DayPlan {
  day: number;
  date: string;
  weekday: string;
  title: string;
  summary?: string;
  start_time?: string;
  end_time?: string;
  items: PlanItem[];
  weather?: DayWeather | null;
  alternatives?: DayAlternative[];
  daily_cost?: {
    meals_per_person?: number;
    tickets_per_person?: number;
    local_transport_per_person?: number;
    hotel_group?: number;
    per_person_total?: number;
    group_total?: number;
  };
  weather_adjusted?: boolean;
  [key: string]: any;
}

export interface Itinerary {
  days: DayPlan[];
  start_date?: string;
  days_count?: number;
  transport_mode?: string;
  pace?: string;
  generated_at?: string;
  planner?: string;
  ai_enhanced?: boolean;
  [key: string]: any;
}

export interface Budget {
  currency: string;
  travelers_count: number;
  days: number;
  per_person: Record<string, number>;
  total: Record<string, number>;
  estimated_total: number;
  estimated_per_person: number;
  within_budget: boolean | null;
  over_budget_amount: number;
  budget_per_person?: number | null;
  budget_total?: number | null;
  accommodation_estimate?: { rooms: number; nights: number; avg_price: number; total: number };
  assumptions?: string[];
}

export interface AnalysisDimension {
  label: string;
  score: number;
}

export interface Analysis {
  dimensions?: Record<string, AnalysisDimension>;
  total_score?: number;
  pros?: string[];
  cons?: string[];
  best_for?: string;
  ai_comment?: string;
  stats?: Record<string, any>;
}

export interface Plan {
  id: number;
  trip_id: number;
  code: string;
  name: string;
  style: string;
  summary: string;
  highlights: string[];
  analysis: Analysis;
  itinerary: Itinerary;
  budget: Budget;
  accommodation: Record<string, any>;
  notes: { type: string; title: string; content: string }[];
  alternatives: any[];
  total_score: number;
  ai_enhanced: boolean;
  ai_model?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface TripMember {
  user_id: number;
  username: string;
  display_name: string;
  role: string;
}

export interface Trip {
  id: number;
  owner_id: number;
  title: string;
  destination_id: number | null;
  destination_name: string;
  start_date: string;
  days: number;
  travelers: { count?: number; children?: number; elderly?: number; group_type?: string; member_names?: string[] };
  constraints: Record<string, any>;
  status: string;
  selected_plan_id: number | null;
  cover_image?: string | null;
  share_enabled: boolean;
  share_token?: string | null;
  access_role?: string;
  owner?: { username: string; display_name: string };
  members?: TripMember[];
  plans?: Plan[];
  generation?: {
    parse?: any;
    warnings?: string[];
    weather?: any;
    ai_enhanced?: boolean;
    planner?: string;
  };
  plan_count?: number;
  selected_plan?: any;
  version?: number;
  created_at?: string;
  updated_at?: string;
}

export interface Poi {
  id: number;
  destination_id: number;
  name: string;
  category: string;
  address: string;
  lat: number;
  lon: number;
  open_hours: string;
  ticket_price: string;
  ticket_cost: number;
  booking_required: boolean;
  booking_note: string;
  transport: string;
  recommended_minutes: number;
  suitable_for: string[];
  highlights: string;
  issues: string;
  source_name: string;
  source_url: string;
  source_tier: number;
  credibility: string;
  last_verified_at?: string;
  indoor: boolean;
  crowd_level: number;
  tags: string[];
  scores?: Record<string, number>;
  best_time?: string;
  coord_approximate?: boolean;
}

export interface Food {
  id: number;
  name: string;
  kind: string;
  area: string;
  lat?: number | null;
  lon?: number | null;
  description: string;
  price_range: string;
  avg_cost: number;
  source_name?: string;
  source_url?: string;
  credibility?: string;
}

export interface StayArea {
  id: number;
  name: string;
  reason: string;
  price_level: number;
  avg_price: number;
  lat?: number | null;
  lon?: number | null;
  tags: string[];
}

export interface ResearchSource {
  index?: number;
  title: string;
  url: string;
  snippet: string;
  domain?: string;
  source_tier?: number;
  tier_label?: string;
  published?: string;
}

export interface ResearchReport {
  id?: number;
  summary: string;
  sections: { key: string; title: string; query?: string; summary?: string; sources: ResearchSource[] }[];
  sources: ResearchSource[];
  tier_counts?: Record<string, number>;
  engine?: string;
  model?: string | null;
  new_pois?: number;
  warnings?: string[];
  created_at?: string;
}

export interface DestinationBundle {
  destination: {
    id: number;
    name: string;
    province: string;
    country: string;
    description: string;
    history_culture: string;
    best_season: string;
    transport_overview: string;
    tips: string;
    lat: number | null;
    lon: number | null;
    is_seed: boolean;
    source_name: string;
    source_url: string;
    credibility: string;
    last_verified_at?: string;
    poi_count?: number;
    food_count?: number;
    research_count?: number;
  };
  pois: Poi[];
  foods: Food[];
  stay_areas: StayArea[];
  latest_research: ResearchReport | null;
  counts: {
    poi_count: number;
    food_count: number;
    stay_count: number;
    by_tier: Record<string, number>;
    by_credibility: { 高: number; 中: number; "低或待核实": number };
  };
  disclaimer: string;
}

export interface AssistantAction {
  type: string;
  description: string;
  detail?: any;
}

export interface ChatMessage {
  id?: number;
  role: "user" | "assistant";
  content: string;
  actions?: AssistantAction[];
  model?: string | null;
  created_at?: string;
}

export interface LocalAICapability {
  model_id: string;
  label: string;
  usage: string;
  in_app: boolean;
  present_in_gateway: boolean;
  registered_model_id?: number | null;
  enabled?: boolean;
}

export interface LocalAIStatus {
  available: boolean;
  gateway: string;
  gateway_base: string;
  gateway_label: string;
  service: string;
  models: string[];
  model_count: number;
  checked_at: string;
  error: string;
  hint: string;
  builtin_models: { model_id: string; name: string; capability: string; label: string; model_type: string }[];
  capabilities: LocalAICapability[];
}

export interface ModelConfig {
  id: number;
  name: string;
  provider: string;
  base_url: string;
  model_id: string;
  model_type: string;
  functions: string[];
  params: Record<string, any>;
  enabled: boolean;
  is_default: boolean;
  priority: number;
  has_api_key: boolean;
  api_key_masked: string;
  last_test_status?: string | null;
  last_test_at?: string | null;
  last_test_message?: string | null;
  created_at: string;
  updated_at: string;
}

export interface HikingWaypoint {
  name: string;
  lat: number;
  lon: number;
  kind?: string;
  note?: string;
}

export interface HikingElevationPoint {
  d: number;
  ele: number;
}

export interface HikingRouteSummary {
  id: number;
  slug: string;
  name: string;
  name_en: string;
  region: string;
  province: string;
  city: string;
  nearby_destination: string;
  distance_km: number;
  elevation_gain_m: number | null;
  duration_hours: number;
  suggested_days: number;
  duration_note?: string;
  difficulty: string;
  difficulty_label: string;
  rating: number;
  popularity: number;
  rating_source: string;
  best_season: string;
  highlights: string;
  tags: string[];
  is_loop: boolean;
  start_lat?: number | null;
  start_lon?: number | null;
  source_name: string;
  source_url: string;
  // recommendation-only fields
  nearby?: boolean;
  reason?: string;
}

export interface HikingRouteDetail extends HikingRouteSummary {
  description: string;
  tips: string;
  warnings: string;
  access: string;
  waypoints: HikingWaypoint[];
  segments: [number, number][][]; // lon, lat
  elevation_profile: HikingElevationPoint[];
  osm_id?: number | null;
  source_license: string;
  data_note: string;
}

export interface HikingFacet {
  key: string | number;
  label: string;
}

export interface HikingRouteList {
  routes: HikingRouteSummary[];
  total: number;
  all_total: number;
  facets: {
    regions: HikingFacet[];
    provinces: HikingFacet[];
    difficulties: HikingFacet[];
    suggested_days: HikingFacet[];
  };
  data_note: string;
}
