export interface Word {
  text: string;
  start_ms: number;
  end_ms: number;
  confidence?: number;
  speaker?: string;
}

export interface Review {
  code: string;
  reason: string;
}

export interface Cue {
  id: string;
  start_ms: number;
  end_ms: number;
  text: string;
  words: Word[];
  speaker?: string | null;
  provenance: "script" | "transcription" | "import" | "translation" | "edited" | string;
  edited: boolean;
  confidence?: number;
  review?: Review;
  source_id?: string;
}

export interface Track {
  id: string;
  language: string;
  role: "primary" | "secondary" | "translation" | "caption" | string;
  name: string;
  style_id: string | null;
  cues: Cue[];
}

export interface Media {
  path: string;
  kind?: string | null;
  name?: string;
  duration_ms?: number | null;
  width?: number | null;
  height?: number | null;
  fps?: number | null;
  timeline_start_ms?: number;
  size?: number | null;
  mtime?: number | null;
}

export interface Settings {
  timing: {
    offset_ms: number;
    min_dur_ms: number;
    gap_ms: number;
    hold_ms: number;
    linger_ms: number;
  };
  captions: {
    max_primary: number;
    max_secondary: number;
    min_len: number;
    max_lines: number;
    preset: string;
  };
  transcription: {
    engine: string;
    model: string;
    language: string;
  };
}

export interface Style {
  id: string;
  name: string;
  [key: string]: unknown;
}

export interface Project {
  schema_version: number;
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
  media: Media;
  settings: Settings;
  styles: Style[];
  render_targets: unknown[];
  sources: unknown[];
  tracks: Track[];
}

export interface Flag {
  code: string;
  track: string;
  label: string;
}

export interface Issue {
  track_id: string;
  cue_id: string;
  code: string;
  label: string;
  track: string;
}

export interface TrackView {
  cues: Record<string, Flag[]>;
  counts: Record<string, number>;
  cue_count: number;
  cjk: boolean;
}

export interface ProjectView {
  tracks: Record<string, TrackView>;
  issues: Issue[];
}

export interface HistoryInfo {
  can_undo: boolean;
  can_redo: boolean;
  undo_label: string | null;
  redo_label: string | null;
  depth: number;
  length: number;
}

export interface Job {
  running: boolean;
  lines: string[];
  exit_code: number | null;
  command?: string[] | null;
  json_path?: string | null;
  json_ready?: boolean;
  started?: number | null;
  result?: unknown;
  error?: string | null;
  reused?: boolean;
}

export interface Proposal {
  start_ms: number;
  end_ms: number;
  text: string;
  words: Word[];
  reason: string;
  source?: string;
  confidence?: number;
}

export interface EngineInfo {
  autosubs?: string | null;
  whisper?: {
    binary?: string | null;
    ffmpeg?: string | null;
    models?: Array<{ name: string; path: string; size: number }>;
    default?: string | null;
  };
  platform?: string;
}

export interface Snapshot {
  open: boolean;
  path: string | null;
  dirty: boolean;
  conflict: string | null;
  saved_at: number | null;
  history: HistoryInfo;
  can_undo: boolean;
  can_redo: boolean;
  project?: Project;
  view?: ProjectView;
  engine?: EngineInfo;
  job?: Job;
  transcript?: {
    path: string;
    language: string | null;
    provider: string;
    word_count: number;
    model: string | null;
  } | null;
  proposal_count?: number | null;
  presets?: string[];
  result?: unknown;
  changed?: boolean;
  files?: string[];
  outdir?: string;
  formats?: string[];
  proposals?: Proposal[];
  issues?: Flag[] & Array<{ cue_index?: number; code: string; label: string }>;
  segmentation?: {
    proposals: Proposal[];
    issues: Array<{ cue_index: number; code: string; label: string }>;
    word_count: number;
    options: Record<string, unknown>;
  };
  transcript_path?: string;
}

export interface BrowseEntry {
  name: string;
  path: string;
  is_dir: boolean;
  ext?: string;
  size?: number;
}

export interface BrowseResult {
  path: string;
  parent: string | null;
  home: string;
  dirs: BrowseEntry[];
  files: BrowseEntry[];
}

export interface OperationResult extends Snapshot {
  result?: Record<string, unknown>;
  changed?: boolean;
}

declare global {
  interface Window {
    APOLLOSUBTITLES_TOKEN: string;
    APOLLOSUBTITLES_VERSION: string;
  }
}
