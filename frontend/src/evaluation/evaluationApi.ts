import type { QuestionType } from "../questions/questionApi";

export const evaluationUrl = "/api/staff/evaluations/";
export const evaluationStatuses = {
  pending: "Pending", auto_graded: "Auto-Graded", awaiting_manual: "Awaiting Manual Evaluation",
  in_progress: "In Progress", completed: "Completed",
};
export type EvaluationStatus = keyof typeof evaluationStatuses;
export type EvaluationPermissions = Record<"view" | "mark" | "reevaluate", boolean>;
export type EvaluationRow = {
  id: string; candidate: string; employee_id: string; exam: string; category: string;
  version: number; submitted_at: string; status: EvaluationStatus; evaluated_questions: number; total_questions: number;
};
export type Result = {
  revision: number; maximum_marks: string; automatic_marks: string; manual_marks: string;
  obtained_marks: string; percentage: string; passing_threshold: string; passed: boolean; finalized_at: string;
};
export type EvaluationQuestion = {
  id: number; text: string; type: QuestionType; options: { id: number; text: string; is_correct: boolean }[];
  correct_boolean: boolean | null; maximum_marks: string; answer: number[] | boolean | string | null;
  expected_answer: string; evaluation_guidelines: string; explanation: string; language: string;
  test_cases: { input_data: string; expected_output: string }[];
  method: "automatic" | "manual" | "programming" | null; status: EvaluationStatus;
  automatic_details?: {
    fallback_reason?: string;
    job?: string;
    proposal?: {
      awarded_marks: string; model: string; provider: string; explanation: string; feedback: string;
      criteria: { name: string; assessment: string }[];
      missing_concepts: string[]; incorrect_statements: string[];
    };
  };
  marks: string | null; evaluator: string | null; comments: string; evaluated_at: string | null; finalized_at: string | null;
  execution?: { status: string; passed_cases: number; failed_cases: number; disabled_reason: string };
};
export type EvaluationDetail = EvaluationRow & {
  integrity_submitted: boolean;
  snapshots?: { id: number; captured_at: string }[];
  tab_switches: { left_tab_at: string; returned_at: string | null; counted?: boolean }[];
  revision: number | null; questions: EvaluationQuestion[]; result: Result | null; previous_results: Result[];
};
export type EvaluationAudit = {
  id: number; action: string; actor: string | null; question_id: number | null; revision: number; created_at: string;
  before: { marks?: string | null; comments?: string }; after: { marks?: string | null; comments?: string; reason?: string };
};
