export const QUESTION_TYPES = {
  single_choice: "Single-choice MCQ",
  multiple_select: "Multiple-select MCQ",
  true_false: "True/False",
  descriptive: "Descriptive",
  programming: "Programming",
};
export const DIFFICULTIES = { easy: "Easy", medium: "Medium", hard: "Hard" };
export const LANGUAGES = {
  python: "Python", javascript: "JavaScript", typescript: "TypeScript", java: "Java", csharp: "C#", c: "C", cpp: "C++",
};

export type QuestionType = keyof typeof QUESTION_TYPES;
export type Difficulty = keyof typeof DIFFICULTIES;
export type Category = { code: string; label: string; default_passing_score?: string };
export type QuestionPermissions = Record<"view" | "add" | "change" | "delete", boolean>;
export type QuestionSummary = {
  id: number;
  text: string;
  question_type: QuestionType;
  category: string;
  marks: string;
  difficulty: Difficulty;
  is_active: boolean;
  is_demo: boolean;
  created_at: string;
};
export type QuestionFields = Omit<QuestionSummary, "id" | "created_at" | "is_demo"> & {
  explanation: string;
  correct_boolean: boolean | null;
  expected_answer: string;
  evaluation_guidelines: string;
  evaluation_mode: "auto" | "manual";
  language: keyof typeof LANGUAGES | "";
  input_description: string;
  output_description: string;
  constraints: string;
  sample_input: string;
  sample_output: string;
  options: { text: string; is_correct: boolean }[];
  test_cases: { input_data: string; expected_output: string }[];
};
export type Question = QuestionSummary & QuestionFields;
export type QuestionPage = {
  count: number;
  next: string | null;
  previous: string | null;
  results: QuestionSummary[];
};
export type BankSummary = {
  total: number;
  active: number;
  inactive: number;
  by_category: Record<string, number>;
  by_type: Record<string, number>;
  by_difficulty: Record<string, number>;
};
export type ImportResult = {
  total: number;
  successful: number;
  failed: number;
  failures: { row: number; errors: unknown }[];
};
export const questionUrl = "/api/staff/questions/";

export function describeErrors(value: unknown, field = ""): string[] {
  if (typeof value === "string") return [field ? `${field}: ${value}` : value];
  if (Array.isArray(value)) {
    return value.flatMap((entry, index) =>
      describeErrors(entry, typeof entry === "string" ? field : `${field} ${index + 1}`),
    );
  }
  if (!value || typeof value !== "object") return [];
  return Object.entries(value).flatMap(([key, entry]) => {
    const label = key.replace(/_/g, " ");
    return describeErrors(entry, key === "detail" ? field : [field, label].filter(Boolean).join(" · "));
  });
}

export async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(url, { cache: "no-store", ...options });
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null);
    const errors = describeErrors(data);
    throw new Error(errors.join(" ") || `Request failed (${response.status}).`);
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : "The request failed. Please try again.";
}
