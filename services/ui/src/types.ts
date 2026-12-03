// Mirrors schemas/profile_fields.schema.json and the M2 responses.

export type Goal = "startup" | "portfolio" | "course_project";
export type Compute = "laptop" | "free_gpu" | "paid";

export interface ProfileFields {
  skills: string[];
  hours_per_week: number;
  weeks_available: number;
  team_size: number;
  compute: Compute;
  goal: Goal;
  interests: string[];
}

export interface ProfileOut {
  profile: ProfileFields & { user_id: string };
  version: number;
  updated_at: string;
}

export interface Idea {
  id: string;
  title: string;
  source: string;
  latest_version: number;
  created_at: string;
}

export interface TokenOut {
  access_token: string;
  user_id: string;
}
