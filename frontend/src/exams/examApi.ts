import { QUESTION_TYPES, type QuestionSummary, type QuestionType } from "../questions/questionApi";

export const examUrl = "/api/staff/exams/";
export const EXAM_STATUSES = { draft: "Draft", published: "Published", unpublished: "Unpublished", expired: "Expired" };
export type ExamStatus = keyof typeof EXAM_STATUSES;
export type ExamPermissions = Record<"view" | "add" | "change" | "delete", boolean>;
export type Distribution = Record<QuestionType, number>;
export const EMPTY_DISTRIBUTION: Distribution = {
  single_choice: 0, multiple_select: 0, true_false: 0, descriptive: 0, programming: 0,
};

export type ExamConfiguration = {
  integrity_policy: {
    require_fullscreen?: boolean; require_camera?: boolean; require_microphone?: boolean;
    live_monitoring?: boolean;
    detect_faces?: boolean; detect_audio_activity?: boolean;
    snapshot_interval?: number | null; snapshot_retention_days?: number;
    detect_tab_switches?: boolean; detect_blur?: boolean; submission_threshold?: number | null;
  };
  access_mode: "open_portal" | "invitation_only";
  title: string;
  description: string;
  instructions: string;
  category: string;
  duration_minutes: number;
  passing_percentage: string;
  max_attempts: number;
  starts_at: string;
  ends_at: string;
  randomize_questions: boolean;
  randomize_options: boolean;
  distribution: Distribution;
};
export type ExamSummary = Pick<ExamConfiguration,
  "title" | "category" | "duration_minutes" | "passing_percentage" | "max_attempts" | "starts_at" | "ends_at" | "access_mode"
> & {
  id: number;
  status: ExamStatus;
  state: Exclude<ExamStatus, "expired">;
  question_count: number;
  candidate_count?: number;
  total_marks: string;
  latest_version: number | null;
  created_at: string;
  updated_at: string;
  created_by: number | null;
};
export type SelectedQuestion = Pick<QuestionSummary, "id" | "text" | "question_type" | "difficulty" | "category" | "marks">
  & { is_active?: boolean };
export type Exam = ExamSummary & ExamConfiguration & { selected_questions: SelectedQuestion[] };
export type ExamPreview = {
  configuration: ExamConfiguration;
  version: number | null;
  total_marks: string;
  questions: (SelectedQuestion & {
    options: { text: string }[];
    language: string;
    input_description: string;
    output_description: string;
    constraints: string;
    sample_input: string;
    sample_output: string;
  })[];
};
export type ExamVersion = { number: number; published_at: string; total_marks: string; question_count: number };
export type Page<T> = { count: number; next: string | null; previous: string | null; results: T[] };

export function distributionFor(questions: SelectedQuestion[]): Distribution {
  const counts = { ...EMPTY_DISTRIBUTION };
  for (const question of questions) counts[question.question_type]++;
  return counts;
}

export function matchesDistribution(expected: Distribution, actual: Distribution) {
  return (Object.keys(QUESTION_TYPES) as QuestionType[]).every(type => expected[type] === actual[type]);
}

export function totalMarks(questions: SelectedQuestion[]) {
  return (questions.reduce((cents, question) => cents + Math.round(Number(question.marks) * 100), 0) / 100).toFixed(2);
}

export function dateLabel(value: string) {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function localDateInput(value: string) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
}
