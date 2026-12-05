export type CurrentUser = {
  employee_id: string;
  full_name: string;
  email: string;
  department_code: string;
  role: "EMPLOYEE" | "MANAGER" | "FINANCE" | "ADMIN" | "SENIOR_APPROVER";
  source_role: string | null;
  permissions: string[];
  session_expires_at: string;
};

export type ApiError = { error: { code: string; message: string; correlation_id?: string } };
