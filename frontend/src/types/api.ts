/** 统一类型定义：与后端 /api/v1 契约保持一致 */

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface User {
  id: string;
  email: string;
  username: string;
  full_name: string;
  role: string;
  is_active: boolean;
  last_login_at?: string | null;
  created_at?: string;
}

export interface LoginResult {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface Project {
  id: string;
  name: string;
  code: string;
  build_unit: string;
  construction_unit: string;
  supervision_unit: string;
  design_unit?: string;
  survey_unit?: string;
  status: string;
  address: string;
  project_type: string;
  structure_type?: string;
  building_area: number | null;
  floors: number | null;
  start_date: string | null;
  planned_end_date: string | null;
  project_manager: string;
  basic_info: Record<string, unknown>;
  owner_id: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreateInput {
  name: string;
  code: string;
  build_unit?: string;
  construction_unit?: string;
  supervision_unit?: string;
  design_unit?: string;
  survey_unit?: string;
  address?: string;
  project_type?: string;
  structure_type?: string;
  building_area?: number | null;
  floors?: number | null;
  start_date?: string | null;
  planned_end_date?: string | null;
  project_manager?: string;
  remarks?: string;
  basic_info?: Record<string, unknown>;
}

export type ProjectUpdateInput = Partial<ProjectCreateInput> & { change_reason?: string };

export interface Member {
  id: string;
  project_id: string;
  user_id: string;
  role: 'owner' | 'reviewer' | 'editor' | 'viewer';
  permissions: Record<string, boolean>;
  username: string;
  full_name: string;
  email: string;
}

export interface StructureNode {
  id: string;
  project_id: string;
  parent_id: string | null;
  name: string;
  code: string;
  node_type: string;
  sort_order: number;
  remark: string;
  attributes: Record<string, unknown>;
  children: StructureNode[];
  document_count: number;
}

export interface StructureNodeInput {
  name: string;
  parent_id?: string | null;
  code?: string;
  node_type?: string;
  sort_order?: number;
  remark?: string;
  attributes?: Record<string, unknown>;
}

export interface Category {
  id: string;
  project_id: string;
  parent_id: string | null;
  name: string;
  code: string;
  sort_order: number;
  catalog_node_code: string;
  required_qty: number | null;
  default_template_code: string;
  standard_clause_refs: string[];
  document_count: number;
  children: Category[];
}

export interface CategoryInput {
  name: string;
  parent_id?: string | null;
  code?: string;
  sort_order?: number;
  catalog_node_code?: string;
  required_qty?: number | null;
  default_template_code?: string;
  standard_clause_refs?: string[];
}

export interface TemplateMeta {
  id: string;
  template_code: string;
  template_name: string;
  category: string;
  professional_type: string;
  applicable_region: string;
  standard_reference: string;
  current_version: number;
  status: string;
  source_note: string;
  description: string;
  document_type?: string;
  project_type?: string;
  standard_code?: string;
  standard_name?: string;
  standard_version?: string;
  standard_effective_date?: string | null;
  standard_expiry_date?: string | null;
  keywords?: string;
  applicable_scope?: string;
  tags?: string;
  stages?: string;
  document_category?: string;
  usage_notes?: string;
  visibility?: 'public' | 'private';
  status_reason?: string;
  status_changed_at?: string | null;
  review_state?: string;
  review_version_id?: string | null;
  approved_review_id?: string | null;
  approved_content_hash?: string;
  created_by?: string | null;
  created_at: string;
  updated_at: string;
}

export interface TemplateVersion {
  id: string;
  template_id: string;
  version: number;
  field_schema: FieldSchema;
  table_layout: TableLayout;
  validation_rules: Record<string, unknown>;
  print_config: PrintConfig;
  formulas?: Record<string, string>;
  metadata_snapshot?: Record<string, unknown>;
  schema_version?: string;
  status: string;
  change_summary: string;
  published_at?: string | null;
  created_at: string;
}

export interface FieldDef {
  name: string;
  label: string;
  type: 'text' | 'textarea' | 'number' | 'date' | 'select' | 'multiselect' | 'checkbox' | 'dynamic_table' | 'autofill' | 'readonly';
  required?: boolean;
  autoFill?: boolean;
  options?: Array<string | { label: string; value: string }>;
  default?: unknown;
  min?: number;
  max?: number;
  pattern?: string;
  columns?: Array<{ name: string; label: string; type?: string }>;
  tip?: string;
}

export interface FieldSchema {
  fields: FieldDef[];
  groups?: Array<{ title: string; fields: string[] }>;
}

export interface MergeRange {
  r1: number;
  c1: number;
  r2: number;
  c2: number;
}

export type CellTypeKind = 'text' | 'date' | 'number' | 'signature' | 'select';

export interface CellType {
  type: CellTypeKind;
  /** 仅 select 类型使用 */
  options?: string[];
}

export interface TableLayout {
  rows: number;
  cols: number;
  /** 列宽相对权重，前端按百分比、后端按总宽归一化 */
  colWidths?: number[];
  /** 行高，单位毫米（mm），与后端 PDF 输出一致 */
  rowHeights?: number[];
  headerRows?: number;
  merges: MergeRange[];
  styles?: Record<string, CellStyle>;
  /** 按 A1 坐标记录的单元格类型 */
  cellTypes?: Record<string, CellType>;
  /** 打印时是否重复表头，默认 true */
  repeatHeader?: boolean;
  /** 打印时是否显示页码，默认 true */
  showPageNumbers?: boolean;
  /** 打印时是否显示总页数，默认 true */
  showTotalPages?: boolean;
  /** 打印页脚文案 */
  footer?: string;
}

export interface CellStyle {
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
  align?: 'left' | 'center' | 'right';
  valign?: 'top' | 'middle' | 'bottom';
  fontSize?: number;
  /** 模板样式使用下划线命名，读取时与 fontSize 等价 */
  font_size?: number;
  color?: string;
  background?: string;
  border?: boolean;
}

export type CellValue = string | { value: string; style?: CellStyle };

export interface PrintConfig {
  page_size: string;
  orientation: 'portrait' | 'landscape';
  margins: { top: number; bottom: number; left: number; right: number };
  signature?: string;
  font_size?: number;
}

export interface DocumentMeta {
  id: string;
  project_id: string;
  category_id: string | null;
  template_id: string;
  template_version_id: string;
  structure_node_id: string | null;
  title: string;
  code: string;
  status: 'draft' | 'editing' | 'completed' | 'archived';
  version: number;
  created_by: string;
  updated_by: string;
  created_at: string;
  updated_at: string;
}

export interface DocumentDetail {
  document: DocumentMeta;
  data: Record<string, unknown>;
  cells: Record<string, CellValue>;
  computed: Record<string, unknown>;
  formulas: Record<string, string>;
  formula_results: Record<string, string>;
  formula_errors: Record<string, { code: string; message: string; ref?: string }>;
  template: {
    id: string;
    template_code: string;
    template_name: string;
    version: number;
    field_schema: FieldSchema;
    table_layout: TableLayout;
    validation_rules: Record<string, unknown>;
    print_config: PrintConfig;
    formulas?: Record<string, string>;
    metadata_snapshot?: Record<string, unknown>;
    schema_version?: string;
  };
  project_info: Record<string, unknown>;
}

export interface ValidationIssue {
  field: string;
  message: string;
  severity: 'error' | 'warning' | 'info';
  rule_id?: string;
  rule_type?: string;
  coordinate?: string | null;
  row_index?: number | null;
  column_index?: number | null;
  actual_value?: string | null;
  expected_value?: string | null;
  validation_status?: string;
}

export interface MigrationPreview {
  document_id: string;
  source_template_id: string;
  source_template_version_id: string;
  source_version: number;
  target_template_id: string;
  target_template_version_id: string;
  target_version: number;
  source_data_version: number;
  layout_mode: 'target' | 'preserve';
  field_mappings: Array<Record<string, unknown>>;
  added_fields: string[];
  removed_fields: string[];
  changed_fields: Array<Record<string, unknown>>;
  layout: Record<string, unknown>;
  rules: Record<string, unknown>;
  unmapped_data: Array<Record<string, unknown>>;
  conflicts: Array<Record<string, unknown>>;
  errors: string[];
  validation: { valid: boolean; issues: ValidationIssue[]; error_count: number; warning_count: number };
  lost_cells: Array<Record<string, unknown>>;
  data_preview: Record<string, unknown>;
  cells_preview_count: number;
  can_migrate: boolean;
}

export interface DocumentMigration {
  id: string;
  document_id: string;
  source_template_version_id: string;
  target_template_version_id: string;
  source_data_version: number;
  target_data_version: number | null;
  operator_id: string;
  migration_mapping: Record<string, unknown>;
  migration_status: string;
  validation_result: Record<string, unknown>;
  error_details: Record<string, unknown>;
  created_at: string;
  completed_at?: string | null;
}

export interface DocumentVersion {
  id: string;
  document_id: string;
  version: number;
  data: Record<string, unknown>;
  cells: Record<string, CellValue>;
  computed: Record<string, unknown>;
  template_version_id: string;
  reason: string;
  change_summary: string;
  created_by: string;
  created_at: string;
}

export interface Attachment {
  id: string;
  document_id: string;
  original_name: string;
  content_type: string;
  size: number;
  checksum: string;
  uploaded_by: string;
  created_at: string;
}

export interface ExportJob {
  id: string;
  project_id: string;
  document_id: string | null;
  export_type: string;
  status: string;
  file_name: string;
  error: string;
  created_at: string;
  finished_at?: string | null;
}

export interface AuditLog {
  id: string;
  actor_name: string;
  action: string;
  target_type: string;
  target_id: string;
  project_id: string | null;
  request_id: string;
  result: string;
  summary: Record<string, unknown>;
  created_at: string;
}

export interface ImportSheet {
  name: string;
  rows: number;
  cols: number;
  cells: Record<string, CellValue>;
  preview: string[][];
  merged_cells: MergeRange[];
}

export interface ImportPreview {
  sheets: ImportSheet[];
  row_count: number;
  col_count: number;
  warnings: string[];
}


export interface ReviewStep {
  id: string;
  reviewer_id: string;
  order_index: number;
  status: string;
  decided_at?: string | null;
  comment: string;
}

export interface ReviewComment {
  id: string;
  author_id: string;
  action: string;
  comment: string;
  created_at: string;
}

export interface TemplateReview {
  id: string;
  template_id: string;
  template_version_id: string;
  content_hash: string;
  state: string;
  mode: 'single' | 'parallel' | 'sequential';
  required_approvals: number;
  version_no: number;
  submitted_by: string;
  submitted_at: string;
  due_at?: string | null;
  decided_at?: string | null;
  decision_reason: string;
  steps: ReviewStep[];
  comments: ReviewComment[];
}

export interface ReviewTask {
  review_id: string;
  step_id: string;
  step_status: string;
  review_state: string;
  template_id: string;
  template_name: string;
  template_code: string;
  version_id: string;
  mode: string;
  required_approvals: number;
  submitted_at: string;
  due_at?: string | null;
}

export interface MigrationJob {
  id: string;
  project_id: string;
  target_template_version_id: string;
  status: string;
  progress: number;
  total_count: number;
  succeeded_count: number;
  failed_count: number;
  skipped_count: number;
  conflict_count: number;
  cancelled_count: number;
  cancel_requested: boolean;
  error: string;
  result_summary: Record<string, unknown>;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface MigrationJobItem {
  id: string;
  document_id: string;
  document_title: string;
  document_version: number;
  status: string;
  attempt_count: number;
  error_code: string;
  error_message: string;
  result: Record<string, unknown>;
  finished_at?: string | null;
}

export interface MigrationJobDetail {
  job: MigrationJob;
  items: MigrationJobItem[];
  item_total: number;
  item_page: number;
  item_page_size: number;
}

export interface BatchAssessment {
  project_id: string;
  target_template_version_id: string;
  summary: {
    total: number;
    migratable: number;
    needs_manual: number;
    blocked: number;
    already_current: number;
    field_mappings: number;
    type_conversions: number;
    dropped_fields: number;
    formula_resets: number;
    conflicts: number;
    validation_errors: number;
    lost_cells: number;
    estimated_cells: number;
    estimated_seconds: number;
    eligibility: Record<string, unknown>;
  };
  items: Array<Record<string, unknown>>;
}

export interface Organization {
  id: string;
  name: string;
  code: string;
  status: string;
  plan: string;
  license_status: string;
  role?: string | null;
}

export interface OrganizationMember {
  id: string;
  organization_id: string;
  user_id: string;
  username: string;
  full_name: string;
  email: string;
  role: string;
  status: string;
  joined_at?: string | null;
}

// ---------------------------------------------------------------- v2.0 P1 标准
export type VerificationState = 'unverified' | 'verified' | 'disputed';
export type StandardCategory = 'national' | 'industry' | 'local' | 'group' | 'enterprise';
export type StandardStatus = 'draft' | 'active' | 'superseded' | 'withdrawn';

export interface StandardMeta {
  id: string;
  code: string;
  name: string;
  category: StandardCategory;
  issuer: string;
  region_code: string;
  professional: string;
  engineering_type: string;
  publication_date: string | null;
  effective_date: string | null;
  expiry_date: string | null;
  status: StandardStatus;
  verification_state: VerificationState;
  verification_note: string;
  source_url: string;
  scope_note: string;
  created_at: string;
  updated_at: string;
}

export interface StandardVersion {
  id: string;
  standard_id: string;
  version_label: string;
  effective_date: string | null;
  expiry_date: string | null;
  status: string;
  content_hash: string;
  notes: string;
  published_at: string | null;
  published_by: string | null;
  created_at: string;
}

export interface StandardApplicability {
  id: string;
  standard_id: string;
  engineering_type: string;
  professional: string;
  mandatory: boolean;
  note: string;
}

export interface StandardSetMember {
  id?: string;
  set_id?: string;
  standard_id: string | null;
  standard_code: string;
  standard_name: string;
  mandatory: boolean;
  sort_order: number;
  note: string;
}

export interface StandardSet {
  id: string;
  code: string;
  name: string;
  version: number;
  region_code: string;
  professional: string;
  engineering_type: string;
  description: string;
  status: string;
  published_at: string | null;
  created_at: string;
  updated_at: string;
  members: StandardSetMember[];
}

export interface StandardSetSummary extends Omit<StandardSet, 'members' | 'description' | 'published_at' | 'created_at' | 'updated_at'> {
  member_count: number;
}

export interface ProjectStandardBinding {
  id: string;
  region_code: string;
  professional_category: string;
  standard_set_id: string | null;
}
