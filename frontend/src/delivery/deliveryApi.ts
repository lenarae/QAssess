import { request, type QuestionType } from "../questions/questionApi";

export const delivery = "/api/delivery/";
export type Answer = { value: number[] | boolean | string | null; review: boolean; revision: number };
export type Answers = Record<string, Answer>;
export type CandidateQuestion = {
  id: number; text: string; question_type: QuestionType; marks: string;
  options: { id: number; text: string }[]; language: string;
  input_description: string; output_description: string; constraints: string; sample_input: string; sample_output: string;
};
export type Attempt = {
  id: string; title?: string; deadline: string; server_now: string; submitted: boolean;
  questions?: CandidateQuestion[]; answers?: Answers;
};
export type Assessment = {
  exam_id: number; version_id: number; title: string; description: string; instructions: string;
  duration_minutes: number; starts_at: string; ends_at: string; can_start: boolean;
};
export type Catalogue = { exams: Assessment[]; active_attempt: string | null };

export function write<T>(path: string, csrf: string, data: object = {}, method = "POST") {
  return request<T>(delivery + path, {
    method, headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(data),
  });
}
