import { Fragment, ChangeEvent, CSSProperties, FormEvent, KeyboardEvent, MouseEvent, PointerEvent, UIEvent, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode, type RefObject } from "react";
import { SkillReviews, SkillReviewActions, useSkillReviews } from "./SkillReviews";
import { runAgentTurn } from "./agentTransport";
import { validatedUploadResponse, type UploadedAttachment } from "./uploadedAttachments";
import {readPendingTurn,savePendingTurn} from "./pendingTurn";
import { SkillTree, type SkillCatalogItem } from "./SkillTree";
import { useTaskActivity } from "./useTaskActivity";
import { ThemePicker } from "./ThemePicker";
import { LanguagePicker } from "./LanguagePicker";
import { currentLanguage, subscribeLanguage, t, uiCount, formatUiDate } from "./i18n";
import { fittedRightPanelWidth } from "./panelLayout";
import type { RegionActions, RegionAttachment } from "./FigureRegion";
import { ImageViewer, type FigureExportActions } from "./ImageViewer";
import { DropletReview, type DropletReviewSaved } from "./DropletReview";
import { FolderPicker } from "./FolderPicker";
import { LocalModels, localModelIcon, localModelStatus, parseLocalCatalog, type LocalCatalog } from "./LocalModels";
import { getInstallationId, UI_STATE_KEY } from "./installIdentity";
import { UpdateControl } from "./UpdateControl";

function WorkbenchDialog({ titleId, onDismiss, returnFocus, children }: {
  titleId: string; onDismiss: () => void; returnFocus?: RefObject<HTMLButtonElement>; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => {
      dialog.close();
      returnFocus?.current?.focus({ preventScroll: true });
    };
  }, [returnFocus]);
  return <dialog ref={ref} className="modal-backdrop" aria-labelledby={titleId} aria-modal="true"
    onCancel={event => { event.preventDefault(); onDismiss(); }}
    onMouseDown={event => { if (event.target === event.currentTarget) onDismiss(); }}>
    {children}
  </dialog>;
}

type JobStatus = "" | "queued" | "running" | "cancelling" | "force_stopping" | "completed" | "failed" | "cancelled" | "completed_with_skips" | "blocked";

type JobSummaryPayload = {
  job_id?: string;
  kind?: string;
  status: JobStatus;
  result?: Record<string, unknown> | null;
};

type PlanPayload = {
  joint?: boolean;
  goal?: string;
  plan_id?: string | null;
  parent_plan_id?: string | null;
  ledger_path?: string | null;
  skills_used?: SkillWorkflowUse[];
  result_evaluation?: ResultEvaluation | null;
  why_this_plan_is_new?: string | null;
  tasks?: AssistantTask[];
  workflow_steps?: WorkflowStep[];
  source_count?: number;
  lines?: string[];
  recommended_task_key?: string | null;
  notes?: string[];
};

type SkillWorkflowUse = {
  skill_id?: string;
  title?: string;
  matched_triggers?: string[];
  workflow_steps?: string[];
  quality_checks?: string[];
};

type WorkflowStep = {
  index: number;
  task_key: string;
  title: string;
  status: string;
  runtime_status?: string;
  rationale?: string;
  expected_output?: string;
  ready?: boolean;
  virtual?: boolean;
  depends_on?: string[];
  missing_inputs?: string[];
};

type SessionInfo = {
  conversation_id?: string;
  session_id: string;
  data_root: string;
  active_path?: string | null;
  data_sources?: DatasetSource[];
  assistant_goal?: string;
  current_phase?: string;
  current_topic?: string | null;
  last_blocker?: string | null;
  last_result_excerpt?: string | null;
  llm_provider?: string | null;
  llm_model?: string | null;
  llm_model_selection?: string | null;
  profile?: Record<string, unknown> | null;
  plan?: PlanPayload | null;
  plan_lines?: string[];
  metadata_ignored?: boolean;
  metadata_override?: Record<string, unknown>;
};

type DatasetSource = {
  source_id: string;
  name: string;
  path: string;
  origin?: string;
  detected_from?: string | null;
  notes?: string[];
};

type DisplayDatasetSource = DatasetSource & {
  display_group?: boolean;
  children?: DatasetSource[];
};

type AssistantTask = {
  key: string;
  title: string;
  rationale: string;
  command_preview: string;
  ready: boolean;
  recommended?: boolean;
  missing_inputs?: string[];
  notes?: string[];
};

type ScanPayload = {
  profile_lines?: string[];
  plan_lines?: string[];
  profile?: Record<string, unknown>;
  plan?: PlanPayload;
  ledger?: LedgerSummary | null;
  llm_status?: Record<string, unknown>;
  session?: SessionInfo;
};

type MetadataProfilePayload = {
  available?: boolean;
  selected_table?: string | null;
  sample_id_col?: string | null;
  label_col?: string | null;
  label_classes?: Record<string, number>;
  labeled_samples?: number;
  matched_samples?: number;
  coverage?: number;
  confidence?: number;
  supervision_mode?: string;
  modeling_backend?: string;
  warnings?: string[];
};

type JobEvent = {
  kind?: string;
  phase?: string;
  message?: string;
  lines?: string[];
  round?: number;
  task_key?: string;
  title?: string;
  status?: string;
  job_status?: string;
  workflow_index?: number | null;
  workflow_steps?: WorkflowStep[];
  summary_excerpt?: string;
  failure?: Record<string, unknown>;
  payload?: Record<string, unknown>;
  [key: string]: unknown;
};

type Artifact = {
  id?: string;
  path: string;
  dataset_relative_path?: string;
  name: string;
  size_bytes: number;
  modified_time?: number;
  mime: string;
};

type ResultsPayload = {
  conversation_id?: string;
  source_paths?: string[];
  data_root: string;
  dataset_resolved: string;
  result_roots?: string[];
  analysis_root: string;
  visualisation_root: string;
  preprocessing_root: string;
  experiments_root: string;
  models_root: string;
  artifacts: Artifact[];
  ledger?: LedgerSummary | null;
  latest_result_evaluation?: ResultEvaluation | null;
};

type LedgerPlanHistoryItem = {
  snapshot?: PlanPayload;
  plan_id?: string | null;
  parent_plan_id?: string | null;
  created_at?: string | null;
  recommended_task_key?: string | null;
  why_this_plan_is_new?: string | null;
  ledger_path?: string | null;
};

type LedgerSummary = {
  ledger_root?: string | null;
  plan_count?: number;
  run_count?: number;
  result_evaluation_count?: number;
  current_plan_id?: string | null;
  latest_result_evaluation_id?: string | null;
  plan_history?: LedgerPlanHistoryItem[];
};

type MinimumOutputContract = {
  data_situation?: string;
  required_outputs?: string[];
  satisfied?: boolean;
  evidence?: string[];
  blocker?: string;
};

type ResultEvaluation = {
  evaluation_id?: string | null;
  artifact_set_id?: string;
  created_at?: string;
  ledger_path?: string | null;
  scientific_signal?: string;
  qc_status?: string;
  main_findings?: string[];
  recommended_followups?: string[];
  do_not_repeat?: string[];
  minimum_output_contract?: MinimumOutputContract[];
  artifact_counts?: Record<string, number>;
  warnings?: string[];
  executed_task_keys?: string[];
  failed_task_keys?: string[];
};

type ResultsSnapshot = {
  id: string;
  createdAt: string;
  label: string;
  artifactCount: number;
  signature: string;
  sessionId?: string | null;
  selectedArtifactPath?: string | null;
  payload: ResultsPayload;
};

type PlanSnapshot = {
  id: string;
  createdAt: string;
  label: string;
  stepCount: number;
  recommendedTitle?: string | null;
  markdown: string;
  payload: PlanPayload;
};

type ConversationRunState = {
  sourcePaths?: string[];
  scanResult?: ScanPayload | null;
  planSnapshot?: PlanSnapshot | null;
  results?: ResultsPayload | null;
  resultsSessionId?: string | null;
  resultsHistory?: ResultsSnapshot[];
  activeResultsSnapshotId?: string | null;
  manualResultsSnapshotId?: string | null;
  selectedArtifact?: Artifact | null;
  dismissedArtifactPaths?: string[];
  rightPanelMode?: "results" | "plan";
  resultsOpen?: boolean;
};

type DeleteResultsResponse = {
  deleted?: string[];
  missing?: string[];
  skipped?: string[];
  errors?: string[];
  results?: ResultsPayload | null;
};

type FilePreview = {
  path: string;
  content: string;
  truncated: boolean;
};

type TablePreview = {
  columns: string[];
  rows: string[][];
  rowLimitHit: boolean;
  columnLimitHit: boolean;
};

type SkillItem = {
  skill_id: string;
  title: string;
  source: string;
  domains?: string[];
  path?: string;
  summary?: string;
};

type SkillLibraryPayload = {
  catalog?: SkillCatalogItem[];
  user_skill_root: string;
  default_skill_root: string;
  count: number;
  default_count: number;
  user_count: number;
  skills: SkillItem[];
};

type MessagePayload = ScanPayload & {
  runtime?: string;
  plan_changed?: boolean;
  route?: "chat" | "attach_source" | "scan" | "plan" | "run" | "results" | "metadata" | "skills" | "stop";
  reply?: string;
  dataset_path?: string;
  task_key?: string;
  task_title?: string;
  thread_id?: string;
  execution_mode?: "single" | "autopilot";
  action?: {
    type?: string;
    execution_mode?: "single" | "autopilot";
    task_selector?: string;
  } | null;
};

type ChatMessage = {
  images?: UploadedAttachment[];
  files?: UploadedAttachment[];
  role: "user" | "agent";
  title?: string;
  body: string;
  responseMs?: number;
};

function LiquidAgentMark({ className = "" }: { className?: string }) {
  return <img className={className} src="/liquid-agent-drop-logo-v3.png" alt="" aria-hidden="true" draggable={false} />;
}

function formatThoughtDuration(ms?: number): string | null {
  if (!ms || !Number.isFinite(ms) || ms < 250) return null;
  const seconds = Math.max(1, Math.round(ms / 1000));
  return t("Thought for {0}s", { 0: seconds });
}

const OPERATION_STATUS_LABELS: Record<string, string> = {
  "choose-directory": "Opening folder picker",
  "create-session": "Creating local workspace",
  "add-source": "Scanning dataset folder",
  scan: "Scanning dataset files",
  "task-run": "Running selected task",
  autopilot: "Starting analysis run",
  results: "Refreshing results",
  "method-advice": "Generating method advice",
  upload: "Processing attachment",
};

function operationStatusLabel(busy: string | null, jobStatus: JobStatus): string {
  if (jobStatus === "queued") return "Queued analysis run";
  if (jobStatus === "running") return "Running analysis";
  if (jobStatus === "cancelling") return "Stopping analysis";
  if (jobStatus === "force_stopping") return "Cancelling analysis";
  if (!busy) return "";
  return OPERATION_STATUS_LABELS[busy] || "";
}

function runStopButtonLabel(cancelRequested: boolean, forceAvailable: boolean): string {
  if (forceAvailable) return "Cancel run";
  if (cancelRequested) return "Stop requested";
  return "Stop";
}

function runStopButtonTitle(cancelRequested: boolean, forceAvailable: boolean): string {
  if (forceAvailable) return "Cancel the current run and keep the local web service open.";
  if (cancelRequested) return "Safe stop has been requested. Cancel run will appear automatically if the task does not checkpoint quickly.";
  return "Request a safe stop at the next checkpoint.";
}

type ArtifactLinkResolver = (id: string) => (() => void) | undefined;
type ArtifactDownloadResolver = (path: string) => { href: string; name: string } | undefined;

function renderMarkdownInline(text: string, keyPrefix: string, resolveArtifact?: ArtifactLinkResolver, resolveDownload?: ArtifactDownloadResolver): Array<string | JSX.Element> {
  const nodes: Array<string | JSX.Element> = [];
  // Recognize a dollar-delimited scalar or scalar assignment without treating prices or display math as markup.
  const pattern = /(<[bB][rR]\s*\/?>|!\[[^\]]*]\((https?:\/\/[^)\s]+|data:image\/[^)\s]+)\)|`[^`]+`|\*\*[^*]+\*\*|\*[^*\n]+\*|\[[^\]]+\]\((https?:\/\/[^)\s]+|\/api\/learning\/exports\/[a-f0-9]{32}|artifact:[a-f0-9]{16}|local report `artifact:[a-f0-9]{16}`|[^)\n]+\.(?:svg|pdf))\)|\$[a-z](?:[ \t]*=[ \t]*[+-]?(?:\d+(?:\.\d+)?|\.\d+))?\$(?![\d$]))/gi;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let index = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) nodes.push(text.slice(lastIndex, match.index));
    const token = match[0];
    const key = `${keyPrefix}-${index}`;
    if (/^<br\s*\/?>$/i.test(token)) {
      nodes.push(<br key={key} />);
    } else if (token.startsWith("![")) {
      const label = token.slice(2, token.indexOf("](")) || "Markdown image";
      const src = match[2];
      nodes.push(<img key={key} className="markdown-inline-image" src={src} alt={label} loading="lazy" />);
    } else if (token.startsWith("`")) {
      nodes.push(<code key={key}>{token.slice(1, -1)}</code>);
    } else if (token.startsWith("$")) {
      const before = text[match.index - 1];
      nodes.push(before === "\\" || before === "$" ? token : token.slice(1, -1));
    } else if (token.startsWith("**")) {
      nodes.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("*")) {
      nodes.push(<em key={key}>{token.slice(1, -1)}</em>);
    } else {
      const label = token.slice(1, token.indexOf("]("));
      const target = match[3];
      const handle = /^artifact:[a-f0-9]{16}$/.test(target) ? target : /^local report `(artifact:[a-f0-9]{16})`$/.exec(target)?.[1];
      const openArtifact = handle ? resolveArtifact?.(handle) : undefined;
      const download = !handle ? resolveDownload?.(target) : undefined;
      if (handle) {
        nodes.push(openArtifact ? <a key={key} href="#results" onClick={event => { event.preventDefault(); openArtifact(); }}>{label}</a> : token);
      } else if (/^\/api\/learning\/exports\/[a-f0-9]{32}$/.test(target)) {
        nodes.push(<a key={key} href={target} download rel="noreferrer">{label}</a>);
      } else if (download) {
        nodes.push(<a key={key} href={download.href} download={download.name}>{label}</a>);
      } else if (/^https?:\/\//i.test(target)) {
        nodes.push(<a key={key} href={target} target="_blank" rel="noreferrer">{label}</a>);
      } else nodes.push(token);
    }
    lastIndex = pattern.lastIndex;
    index += 1;
  }
  if (lastIndex < text.length) nodes.push(text.slice(lastIndex));
  return nodes;
}

function markdownImageSrc(src: string, artifactSessionId?: string | null): string {
  const clean = src.trim().replace(/^<(.+)>$/, "$1").replace(/^["'](.+)["']$/, "$1");
  if (/^(https?:|data:|blob:)/i.test(clean)) return clean;
  if (!artifactSessionId) return clean;
  return `/api/session/${artifactSessionId}/artifact?path=${encodeURIComponent(clean)}`;
}

type OrderedMarkdownItem = {
  text: string;
  details?: string[];
};

function markdownTableCells(row: string): string[] {
  const source = row.trim();
  const cells: string[] = [];
  let cell = "";
  let backslashes = 0;
  for (const character of source) {
    if (character === "|" && backslashes % 2 === 0) {
      cells.push(cell);
      cell = "";
    } else if (character === "|") {
      // Only consume the escape for this pipe; keep other backslashes intact,
      // including those inside inline code and scientific feature identifiers.
      cell = `${cell.slice(0, -1)}|`;
    } else {
      cell += character;
    }
    backslashes = character === "\\" ? backslashes + 1 : 0;
  }
  cells.push(cell);
  if (source.startsWith("|") && cells[0] === "") cells.shift();
  if (source.endsWith("|") && cells[cells.length - 1] === "") cells.pop();
  return cells.map((value) => value.trim());
}

export function MarkdownText({
  text,
  compact = false,
  artifactSessionId = null,
  figureActions,
  publicationActions,
  resolveArtifact,
  resolveDownload,
}: {
  text: string;
  compact?: boolean;
  artifactSessionId?: string | null;
  figureActions?: (src:string)=>RegionActions;
  publicationActions?: (src:string)=>FigureExportActions | undefined;
  resolveArtifact?: ArtifactLinkResolver;
  resolveDownload?: ArtifactDownloadResolver;
}) {
  const inline = (value: string, key: string) => renderMarkdownInline(value, key, resolveArtifact, resolveDownload);
  const lines = String(text || "").replace(/\r\n/g, "\n").split("\n");
  const blocks: JSX.Element[] = [];
  let paragraph: string[] = [];
  let list: string[] = [];
  let orderedList: OrderedMarkdownItem[] = [];
  let orderedStart: number | null = null;
  let nextOrderedStart = 1;
  let table: string[] = [];
  let code: string[] | null = null;

  const renderParagraphLines = (items: string[], keyPrefix: string) =>
    items.flatMap((item, index) => {
      const rendered = inline(item, `${keyPrefix}-${index}`);
      return index < items.length - 1 ? [...rendered, <br key={`${keyPrefix}-br-${index}`} />] : rendered;
    });

  const flushParagraph = () => {
    if (!paragraph.length) return;
    const content = paragraph.map((line) => line.trim()).filter(Boolean);
    if (content.length) {
      blocks.push(<p key={`p-${blocks.length}`}>{renderParagraphLines(content, `p-${blocks.length}`)}</p>);
    }
    paragraph = [];
    nextOrderedStart = 1;
  };
  const flushTable = () => {
    if (!table.length) return;
    const rows = table
      .map(markdownTableCells)
      .filter((row) => row.some(Boolean));
    const separatorIndex = rows.findIndex((row) => row.every((cell) => /^:?-{3,}:?$/.test(cell)));
    if (rows.length >= 2 && separatorIndex === 1) {
      const header = rows[0];
      const body = rows.slice(2);
      blocks.push(
        <div className="markdown-table-wrap" key={`table-${blocks.length}`}>
          <table className="markdown-table">
            <thead>
              <tr>
                {header.map((cell, index) => (
                  <th key={`${cell}-${index}`}>{inline(cell, `th-${blocks.length}-${index}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {body.map((row, rowIndex) => (
                <tr key={`row-${blocks.length}-${rowIndex}`}>
                  {header.map((_, cellIndex) => (
                    <td key={`${rowIndex}-${cellIndex}`}>{inline(row[cellIndex] || "", `td-${blocks.length}-${rowIndex}-${cellIndex}`)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    } else {
      blocks.push(<p key={`p-${blocks.length}`}>{renderParagraphLines(table, `p-${blocks.length}`)}</p>);
    }
    table = [];
  };
  const flushList = () => {
    if (list.length) {
      blocks.push(
        <ul key={`ul-${blocks.length}`}>
          {list.map((item, index) => (
            <li key={`${index}-${item}`}>{inline(item, `ul-${blocks.length}-${index}`)}</li>
          ))}
        </ul>
      );
      list = [];
    }
    if (orderedList.length) {
      const start = orderedStart || nextOrderedStart;
      blocks.push(
        <ol key={`ol-${blocks.length}`} start={start > 1 ? start : undefined}>
          {orderedList.map((item, index) => (
            <li key={`${index}-${item.text}`}>
              {inline(item.text, `ol-${blocks.length}-${index}`)}
              {item.details?.length ? <ul>{item.details.map((detail, detailIndex) =>
                <li key={detailIndex}>{inline(detail, `ol-${blocks.length}-${index}-${detailIndex}`)}</li>
              )}</ul> : null}
            </li>
          ))}
        </ol>
      );
      nextOrderedStart = start + orderedList.length;
      orderedList = [];
      orderedStart = null;
    }
  };

  lines.forEach((rawLine) => {
    const line = rawLine.trimEnd();
    if (line.trim().startsWith("```")) {
      flushParagraph();
      flushList();
      flushTable();
      if (code) {
        blocks.push(<pre key={`code-${blocks.length}`}><code>{code.join("\n")}</code></pre>);
        code = null;
      } else {
        code = [];
      }
      return;
    }
    if (code) {
      code.push(rawLine);
      return;
    }
    if (!line.trim()) {
      flushParagraph();
      flushList();
      flushTable();
      return;
    }
    const image = /^!\[([^\]]*)\]\((.+?)\)$/.exec(line.trim());
    if (image) {
      flushParagraph();
      flushList();
      flushTable();
      const altText = image[1].trim() || "Generated result figure";
      const src = markdownImageSrc(image[2], artifactSessionId);
      blocks.push(
        <figure className="markdown-figure" key={`figure-${blocks.length}`}>
          <ImageViewer src={src} alt={altText} region={figureActions?.(src)} publication={publicationActions?.(src)} />
          {image[1].trim() ? <figcaption>{image[1].trim()}</figcaption> : null}
        </figure>
      );
      return;
    }
    const heading = /^(#{1,6})\s+(.+)$/.exec(line.trim());
    if (heading) {
      flushParagraph();
      flushList();
      flushTable();
      nextOrderedStart = 1;
      const level = heading[1].length;
      const body = inline(heading[2], `h-${blocks.length}`);
      if (level === 1) blocks.push(<h2 key={`h-${blocks.length}`}>{body}</h2>);
      else if (level === 2) blocks.push(<h3 key={`h-${blocks.length}`}>{body}</h3>);
      else blocks.push(<h4 key={`h-${blocks.length}`}>{body}</h4>);
      return;
    }
    if (/^>\s+/.test(line.trim())) {
      flushParagraph();
      flushList();
      flushTable();
      const quote = line.trim().replace(/^>\s+/, "");
      blocks.push(<blockquote key={`quote-${blocks.length}`}>{inline(quote, `quote-${blocks.length}`)}</blockquote>);
      return;
    }
    if (/^(-{3,}|\*{3,})$/.test(line.trim())) {
      flushParagraph();
      flushList();
      flushTable();
      blocks.push(<hr key={`hr-${blocks.length}`} />);
      return;
    }
    const orderedDetail = /^\s{2,}[-*]\s+(.+)$/.exec(line);
    if (orderedDetail && orderedList.length) {
      const lastIndex = orderedList.length - 1;
      const item = orderedList[lastIndex];
      orderedList[lastIndex] = { ...item, details: [...(item.details || []), orderedDetail[1]] };
      return;
    }
    const bullet = /^[-*]\s+(.+)$/.exec(line.trim());
    if (bullet) {
      flushParagraph();
      flushTable();
      if (orderedList.length) flushList();
      list.push(bullet[1]);
      return;
    }
    const ordered = /^(\d+)\.\s+(.+)$/.exec(line.trim());
    if (ordered) {
      flushParagraph();
      flushTable();
      if (list.length) flushList();
      if (!orderedList.length) {
        const parsedStart = Number.parseInt(ordered[1], 10);
        orderedStart = parsedStart > 1 ? parsedStart : nextOrderedStart;
      }
      orderedList.push({ text: ordered[2] });
      return;
    }
    if (/^\|?.+\|.+\|?$/.test(line.trim())) {
      flushParagraph();
      flushList();
      table.push(line.trim());
      return;
    }
    flushTable();
    paragraph.push(line.trim());
  });
  flushParagraph();
  flushList();
  flushTable();
  const unclosedCode = code as string[] | null;
  if (unclosedCode) blocks.push(<pre key={`code-${blocks.length}`}><code>{unclosedCode.join("\n")}</code></pre>);

  return <div className={compact ? "markdown-body compact" : "markdown-body"}>{blocks}</div>;
}

type LlmChoice = {
  provider: string;
  label: string;
  model: string;
  resolved_model?: string;
};

type LlmApiKey = {
  id: string;
  name: string;
  is_default: boolean;
};

type LlmConfigPayload = {
  model_choices?: LlmChoice[];
  catalog_reviewed_at?: string;
  active_provider?: string | null;
  providers?: Record<string, {
    provider: string;
    model?: string | null;
    base_url?: string | null;
    model_path?: string | null;
    api_key_configured?: boolean;
    api_keys?: LlmApiKey[];
    default_api_key_id?: string | null;
    environment_key_configured?: boolean;
  }>;
  status?: Record<string, unknown>;
};

type Conversation = {
  id: string;
  title: string;
  messages: ChatMessage[];
  workspaceId?: string | null;
  runState?: ConversationRunState | null;
  linkedSources?: Array<{id: string; title: string}>;
};

type TrashedConversation = Conversation & {
  purgeStarted?: boolean;
  deletedAt: string;
};

type Workspace = {
  id: string;
  path: string;
  name: string;
};

type AttachmentDraft = {
  prepared?: UploadedAttachment;
  id: string;
  name: string;
  size: number;
  type: string;
  dataUrl: string;
};

type SlashCommand = {
  command: string;
  title: string;
  detail: string;
};

const api = (path: string, init?: RequestInit) => fetch(path, init);
const UI_LAYOUT_VERSION = 3;

const consumeUiResetRequest = () => {
  if (typeof window === "undefined") return false;
  const params = new URLSearchParams(window.location.search);
  const shouldReset = params.get("reset-ui") === "1" || params.get("clear-ui") === "1";
  if (!shouldReset) return false;
  window.localStorage.removeItem(UI_STATE_KEY);
  params.delete("reset-ui");
  params.delete("clear-ui");
  const nextSearch = params.toString();
  window.history.replaceState(null, "", `${window.location.pathname}${nextSearch ? `?${nextSearch}` : ""}${window.location.hash}`);
  return true;
};

const uiStateWasResetOnLoad = consumeUiResetRequest();

const DEFAULT_LLM: LlmChoice = { provider: "openai", label: "GPT-6.1 Terra", model: "auto", resolved_model: "gpt-6.1-terra" };
const DEFAULT_GEMINI_LLM: LlmChoice = { provider: "gemini", label: "Gemini-3.8-Flash", model: "gemini-3.8-flash", resolved_model: "gemini-3.8-flash" };
function llmChoiceName(choice: LlmChoice): string {
  if (choice.provider === "gemini") {
    return choice.label?.replaceAll(" ", "-") || choice.resolved_model || choice.model;
  }
  return (choice.provider === "openai" && choice.label) || choice.resolved_model || choice.model;
}



const SLASH_COMMANDS: SlashCommand[] = [
  { command: "/plan", title: "Plan", detail: "Scan attached sources and refresh the runnable plan." },
  { command: "/run", title: "Run", detail: "Start the current planned analysis." },
  { command: "/results", title: "Results", detail: "Refresh the integrated report and key outputs." },
  { command: "/sources", title: "Sources", detail: "Open the source folder panel." },
  { command: "/methods", title: "Methods", detail: "Generate method and tool advice for the active source." },
  { command: "/help", title: "Help", detail: "Show the available local web commands." },
];

function isLoopbackHost() {
  const host = window.location.hostname;
  return host === "127.0.0.1" || host === "localhost" || host === "::1";
}

function canUseRelativeAgentApi() {
  return isLoopbackHost();
}


function usePageLifecycle() {
  const pageClientIdRef = useRef(`web-${Date.now()}-${Math.random().toString(16).slice(2)}`);

  useEffect(() => {
    if (!canUseRelativeAgentApi()) return undefined;
    const controller = new AbortController();
    let watcher: EventSource | null = null;
    let runtimeConfirmed = false;
    let pageHidden = false;
    const watchUrl = `/api/system/page-watch?client_id=${encodeURIComponent(pageClientIdRef.current)}`;
    const watchPage = () => {
      if (!runtimeConfirmed || controller.signal.aborted) return;
      pageHidden = false;
      watcher?.close();
      watcher = new EventSource(watchUrl);
      watcher.onerror = () => undefined;
    };
    const closePage = () => {
      if (!runtimeConfirmed || pageHidden) return;
      pageHidden = true;
      watcher?.close();
      watcher = null;
      const body = JSON.stringify({ client_id: pageClientIdRef.current });
      const closeUrl = `/api/system/page-close?client_id=${encodeURIComponent(pageClientIdRef.current)}&t=${Date.now()}`;
      if (navigator.sendBeacon?.(closeUrl)) return;
      void fetch(closeUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        keepalive: true,
      }).catch(() => undefined);
    };
    const restorePage = (event: PageTransitionEvent) => {
      if (event.persisted) watchPage();
    };

    // A localhost static preview is not an agent service. Read the current
    // document's identity before opening lifecycle endpoints, without an API probe.
    void fetch(window.location.pathname, {
      cache: "no-store",
      signal: controller.signal,
    }).then((response) => {
      if (controller.signal.aborted || !response.ok
        || response.headers.get("X-Liquid-Agent-Service") !== "liquidbiopsy-agent-web") return;
      runtimeConfirmed = true;
      window.addEventListener("pagehide", closePage);
      window.addEventListener("pageshow", restorePage);
      void fetch("/api/system/page-close-mode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: true }),
        cache: "no-store",
        signal: controller.signal,
      }).catch(() => undefined);
      watchPage();
    }).catch(() => undefined);

    return () => {
      controller.abort();
      watcher?.close();
      window.removeEventListener("pagehide", closePage);
      window.removeEventListener("pageshow", restorePage);
    };
  }, []);
}

export function App() {
  useSyncExternalStore(subscribeLanguage, currentLanguage, () => "en");
  usePageLifecycle();
  return <AgentConsole />;
}

function prettyError(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error);
  try {
    const parsed = JSON.parse(text) as { detail?: unknown };
    if (typeof parsed.detail === "string") return parsed.detail;
  } catch {
    return text;
  }
  return text;
}

function formatBytes(value: number): string {
  if (!Number.isFinite(value)) return "0 B";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

function defaultLeftPanelWidth(viewportWidth: number): number {
  if (!Number.isFinite(viewportWidth) || viewportWidth <= 820) return 320;
  const panelSpace = Math.max(0, viewportWidth - 56);
  return Math.max(320, Math.min(380, Math.round(panelSpace * 0.2)));
}

function defaultRightPanelWidth(viewportWidth: number, leftWidth = defaultLeftPanelWidth(viewportWidth)): number {
  if (!Number.isFinite(viewportWidth) || viewportWidth <= 820) return 320;
  const panelSpace = Math.max(0, viewportWidth - 56);
  const remainingAfterLeft = Math.max(0, panelSpace - leftWidth);
  return Math.max(420, Math.min(820, Math.round(remainingAfterLeft / 2)));
}

function normalizeLeftPanelWidth(value: unknown, viewportWidth: number): number {
  const balanced = defaultLeftPanelWidth(viewportWidth);
  if (typeof value !== "number" || !Number.isFinite(value)) return balanced;
  // Restoring a layout must use the same limits as a manual drag.
  return Math.max(220, Math.min(380, value));
}

function normalizeRightPanelWidth(value: unknown, viewportWidth: number, leftWidth?: number): number {
  const balanced = defaultRightPanelWidth(viewportWidth, leftWidth);
  if (typeof value !== "number" || !Number.isFinite(value)) return balanced;
  return Math.max(360, Math.min(820, value));
}

const NON_RESULT_ARTIFACT_SEGMENTS = new Set([
  "cache",
  "cached_pages",
  "browser_cache",
  "browser-cache",
  "downloaded",
  "download-page",
  "download-pages",
  "download_page",
  "download_pages",
  "downloaded-page",
  "downloaded_page",
  "downloaded_pages",
  "downloaded-pages",
  "external_pages",
  "external-pages",
  "external_page",
  "external-page",
  "external_sites",
  "external-site",
  "external_site",
  "external_html",
  "external-html",
  "html_pages",
  "html-pages",
  "html_page",
  "html-page",
  "input",
  "inputs",
  "input_files",
  "landing_pages",
  "landing-page",
  "landing_page",
  "landing_site",
  "landing-sites",
  "landing-site",
  "metadata",
  "pages",
  "publication_pages",
  "publication-pages",
  "publication_page",
  "publication-page",
  "publication_site",
  "publication-site",
  "publication-sites",
  "raw",
  "site",
  "sites",
  "source_pages",
  "source-pages",
  "source_page",
  "source-page",
  "source_site",
  "source-sites",
  "source-site",
  "source_sites",
  "soft",
  "static_site",
  "static-site",
  "suppl",
  "supplement",
  "supplements",
  "supplementary",
  "webpage",
  "webpages",
  "web-page",
  "web-pages",
  "web_page",
  "web_pages",
  "web_site",
  "web-site",
  "website",
  "websites",
]);

const AGENT_ARTIFACT_SEGMENTS = new Set([
  "analysis",
  "assistant",
  "experiments",
  "feature-store",
  "feature_store",
  "features",
  "preprocessing",
  "reports",
  "reviews",
  "visualisation",
  "visualization",
]);

const AGENT_ARTIFACT_NAMES = new Set([
  "joint_run_summary.md",
  "joint_source_inventory.tsv",
  "liquid_biopsy_method_advice.json",
  "liquid_biopsy_method_advice.md",
  "source_comparison_matrix.tsv",
]);

const AGENT_ARTIFACT_PREFIXES = ["assistant_review_", "autopilot_report_", "cfdna_", "cnv_", "cohort_summary", "fragment_"];

function isHtmlArtifact(artifact?: Artifact | null): boolean {
  if (!artifact) return false;
  const mime = artifact.mime.toLowerCase();
  const name = artifact.name.toLowerCase();
  const path = artifact.path.toLowerCase();
  return mime.includes("text/html") || name.endsWith(".html") || name.endsWith(".htm") || path.endsWith(".html") || path.endsWith(".htm");
}

function artifactPathParts(artifact: Artifact, scope?: ResultsPayload): string[] | null {
  const normalize = (path: string) => path.replace(/\\/g, "/").replace(/\/+$/, "");
  const path = normalize(artifact.path);
  if (path.split("/").some((part) => part === "." || part === "..")) return null;
  let relative = artifact.dataset_relative_path;
  if (relative !== undefined) {
    // The backend classifies within the owned workspace, not its ancestors.
    if (!relative || /^(?:[\\/]|[a-z]:)/i.test(relative) || relative.split(/[\\/]/).some((part) => part === "." || part === "..")) return null;
  } else if (scope) {
    // Older saved payloads lack per-artifact scope. Recover it from their
    // workspace roots, including every source in a joint conversation.
    const absolute = /^(?:\/|[a-z]:)/i.test(path);
    const candidates = absolute || !scope.data_root ? [path] : [normalize(`${scope.data_root}/${path}`), path];
    const roots = [scope.dataset_resolved, ...(scope.result_roots || [])].filter(Boolean).map(normalize).sort((a, b) => b.length - a.length);
    for (const candidate of candidates) {
      const root = roots.find((root) => {
        const windows = /^[a-z]:/i.test(root);
        return (windows ? candidate.toLowerCase() : candidate).startsWith(`${windows ? root.toLowerCase() : root}/`);
      });
      if (root) {
        relative = candidate.slice(root.length + 1);
        break;
      }
    }
    if (relative === undefined && absolute) return null;
  }
  return (relative ?? path).split(/[\\/]/).filter(Boolean).map((part) => part.toLowerCase());
}

function isAgentResultArtifactForDisplay(artifact: Artifact, scope?: ResultsPayload): boolean {
  const parts = artifactPathParts(artifact, scope);
  if (!parts) return false;
  const name = artifact.name.toLowerCase();
  if (!name || name.startsWith(".") || name.startsWith("._") || name.startsWith("geo_")) return false;
  if (parts.some((part) => part.startsWith(".") || part.startsWith("._") || NON_RESULT_ARTIFACT_SEGMENTS.has(part))) return false;
  if (parts.some((part, index) => part === "assistant" && parts[index + 1] === "rollback")) return false;
  if (isHtmlArtifact(artifact)) {
    return false;
  }
  if (AGENT_ARTIFACT_NAMES.has(name)) return true;
  if (AGENT_ARTIFACT_PREFIXES.some((prefix) => name.startsWith(prefix))) return true;
  return parts.some((part) => AGENT_ARTIFACT_SEGMENTS.has(part));
}

function compactResultEvaluation(evaluation?: ResultEvaluation | null): ResultEvaluation | null {
  if (!evaluation) return null;
  return {
    evaluation_id: evaluation.evaluation_id || null,
    artifact_set_id: evaluation.artifact_set_id,
    created_at: evaluation.created_at,
    ledger_path: evaluation.ledger_path || null,
    scientific_signal: evaluation.scientific_signal,
    qc_status: evaluation.qc_status,
    main_findings: textList(evaluation.main_findings, 4),
    recommended_followups: textList(evaluation.recommended_followups, 4),
    do_not_repeat: textList(evaluation.do_not_repeat, 8),
    minimum_output_contract: (evaluation.minimum_output_contract || []).slice(0, 4).map((contract) => ({
      data_situation: contract.data_situation,
      required_outputs: textList(contract.required_outputs, 4),
      satisfied: Boolean(contract.satisfied),
      evidence: textList(contract.evidence, 4),
      blocker: contract.blocker,
    })),
    artifact_counts: evaluation.artifact_counts,
    warnings: textList(evaluation.warnings, 6),
    executed_task_keys: textList(evaluation.executed_task_keys, 12),
    failed_task_keys: textList(evaluation.failed_task_keys, 12),
  };
}

function compactLedgerSummary(ledger?: LedgerSummary | null): LedgerSummary | null {
  if (!ledger) return null;
  return {
    ledger_root: ledger.ledger_root || null,
    plan_count: ledger.plan_count || 0,
    run_count: ledger.run_count || 0,
    result_evaluation_count: ledger.result_evaluation_count || 0,
    current_plan_id: ledger.current_plan_id || null,
    latest_result_evaluation_id: ledger.latest_result_evaluation_id || null,
    plan_history: (ledger.plan_history || []).map((item) => ({
      snapshot: item.snapshot,
      plan_id: item.plan_id || null,
      parent_plan_id: item.parent_plan_id || null,
      created_at: item.created_at || null,
      recommended_task_key: item.recommended_task_key || null,
      why_this_plan_is_new: item.why_this_plan_is_new || null,
      ledger_path: item.ledger_path || null,
    })),
  };
}

function sanitizeResultsPayload(payload: ResultsPayload): ResultsPayload {
  return {
    ...payload,
    ledger: compactLedgerSummary(payload.ledger),
    latest_result_evaluation: compactResultEvaluation(payload.latest_result_evaluation),
    artifacts: payload.artifacts.filter((artifact) => isAgentResultArtifactForDisplay(artifact, payload)),
  };
}

function sanitizeResultsSnapshot(snapshot: ResultsSnapshot): ResultsSnapshot | null {
  const payload = sanitizeResultsPayload(snapshot.payload);
  if (payload.artifacts.length === 0) return null;
  const primaryReport = pickPrimaryReportArtifact(payload.artifacts);
  const selectedArtifactPath =
    primaryReport?.path ||
    (snapshot.selectedArtifactPath && payload.artifacts.some((artifact) => artifact.path === snapshot.selectedArtifactPath)
      ? snapshot.selectedArtifactPath
      : pickDefaultArtifact(payload.artifacts)?.path || null);
  return {
    ...snapshot,
    artifactCount: buildUserFacingArtifacts(payload.artifacts).length,
    label: resultsSnapshotLabel(payload),
    payload,
    selectedArtifactPath,
    signature: resultsSignature(payload),
  };
}

function isPreviewableVisualArtifact(artifact: Artifact): boolean {
  return artifact.mime.startsWith("image/");
}

function isPdfArtifact(artifact?: Artifact | null): boolean {
  return Boolean(artifact && (artifact.mime === "application/pdf" || artifact.name.toLowerCase().endsWith(".pdf")));
}

function isDelimitedArtifact(artifact?: Artifact | null): boolean {
  if (!artifact) return false;
  const name = artifact.name.toLowerCase();
  return (
    name.endsWith(".csv") ||
    name.endsWith(".tsv") ||
    artifact.mime === "text/csv" ||
    artifact.mime === "text/tab-separated-values"
  );
}

function isMarkdownArtifact(artifact?: Artifact | null): boolean {
  if (!artifact) return false;
  const name = artifact.name.toLowerCase();
  return name.endsWith(".md") || name.endsWith(".markdown") || artifact.mime === "text/markdown";
}

function isReportTextArtifact(artifact?: Artifact | null): boolean {
  if (!artifact) return false;
  if (isMarkdownArtifact(artifact)) return true;
  const name = artifact.name.toLowerCase();
  if (!(name.endsWith(".txt") || artifact.mime === "text/plain")) return false;
  return /(report|review|summary|advice|notes?|brief|interpretation|findings)/.test(name);
}

function isBackendOnlyArtifact(artifact?: Artifact | null): boolean {
  if (!artifact) return false;
  const name = artifact.name.toLowerCase();
  if (name.startsWith("assistant_review_")) return true;
  if (name.endsWith(".json") || name.endsWith(".txt")) return true;
  if (name.startsWith("._") || name.startsWith(".")) return true;
  return false;
}

function isConsolidatedReportArtifact(artifact?: Artifact | null): boolean {
  if (!artifact || !isMarkdownArtifact(artifact)) return false;
  const name = artifact.name.toLowerCase();
  const path = artifact.path.toLowerCase();
  return (
    name.startsWith("autopilot_report_") ||
    name.startsWith("joint_autopilot_report_") ||
    name === "cfdna_browser_track_comparison_report.md" ||
    name === "joint_run_summary.md" ||
    name === "liquid_biopsy_method_advice.md" ||
    path.includes("/assistant/reports/") ||
    path.includes("/assistant/joint_reports/")
  );
}

function consolidatedReportPriority(artifact: Artifact): number {
  const name = artifact.name.toLowerCase();
  const path = artifact.path.toLowerCase();
  if (name.startsWith("autopilot_report_") || name.startsWith("joint_autopilot_report_")) return 100;
  if (name === "cfdna_browser_track_comparison_report.md") return 100;
  if (path.includes("/assistant/reports/") || path.includes("/assistant/joint_reports/")) return 80;
  if (name === "joint_run_summary.md") return 70;
  if (name === "liquid_biopsy_method_advice.md") return 50;
  return 10;
}

function pickPrimaryReportArtifact(artifacts: Artifact[]): Artifact | null {
  return [...artifacts]
    .filter(isConsolidatedReportArtifact)
    .sort(
      (a, b) =>
        consolidatedReportPriority(b) - consolidatedReportPriority(a) ||
        artifactModifiedTime(b) - artifactModifiedTime(a) ||
        b.path.localeCompare(a.path)
    )[0] || null;
}

function isPlainTextArtifact(artifact?: Artifact | null): boolean {
  if (!artifact) return false;
  const name = artifact.name.toLowerCase();
  return (
    isMarkdownArtifact(artifact) ||
    name.endsWith(".txt") ||
    name.endsWith(".json") ||
    artifact.mime.startsWith("text/") ||
    artifact.mime === "application/json"
  );
}

function parseDelimitedRows(content: string, delimiter: string, maxRows: number): { rows: string[][]; stoppedEarly: boolean } {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let inQuotes = false;
  let stoppedEarly = false;

  for (let i = 0; i < content.length; i += 1) {
    const char = content[i];
    const next = content[i + 1];
    if (char === '"') {
      if (inQuotes && next === '"') {
        cell += '"';
        i += 1;
      } else {
        inQuotes = !inQuotes;
      }
      continue;
    }
    if (!inQuotes && char === delimiter) {
      row.push(cell);
      cell = "";
      continue;
    }
    if (!inQuotes && (char === "\n" || char === "\r")) {
      if (char === "\r" && next === "\n") i += 1;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
      if (rows.length >= maxRows) {
        stoppedEarly = i < content.length - 1;
        break;
      }
      continue;
    }
    cell += char;
  }

  if (!stoppedEarly && (cell || row.length)) {
    row.push(cell);
    rows.push(row);
  }
  return { rows, stoppedEarly };
}

function buildTablePreview(artifact: Artifact | null, preview: FilePreview | null): TablePreview | null {
  if (!artifact || !preview || preview.path !== artifact.path || !isDelimitedArtifact(artifact)) return null;
  const delimiter = artifact.name.toLowerCase().endsWith(".tsv") || artifact.mime === "text/tab-separated-values" ? "\t" : ",";
  const parsed = parseDelimitedRows(preview.content, delimiter, 61);
  const rows = parsed.rows.filter((row) => row.some((cell) => cell.trim()));
  if (rows.length < 2) return null;
  const totalColumns = Math.max(...rows.map((row) => row.length));
  if (totalColumns < 2) return null;
  const columnLimit = 10;
  const header = rows[0];
  const columns = Array.from({ length: Math.min(totalColumns, columnLimit) }, (_, index) => {
    const value = (header[index] || "").trim();
    return value || `Column ${index + 1}`;
  });
  const bodyRows = rows.slice(1, 51).map((row) => columns.map((_, index) => (row[index] || "").trim()));
  return {
    columns,
    rows: bodyRows,
    rowLimitHit: parsed.stoppedEarly || rows.length > 51 || preview.truncated,
    columnLimitHit: totalColumns > columnLimit,
  };
}

function buildArtifactFollowUpPrompt(
  artifact: Artifact,
  _preview: FilePreview | null,
  mode: "ask" | "next"
): string {
  const lines = [
    "Liquid Agent result follow-up context.",
    "",
    mode === "next"
      ? "Use the selected Liquid Agent result below to recommend the next analysis step."
      : "Review the selected Liquid Agent result below and explain what it means.",
    "",
    `Artifact path: ${artifact.path}`,
    `Artifact type: ${artifact.mime || "unknown"}`,
  ];
  lines.push("Use local tools to summarize this artifact; keep records and file contents local.");
  lines.push("If this report or figure has no direct numeric summary, list registered results and read the related numeric tables and diagnostics. Do not rerun analysis. Continue using the language of our conversation.");
  if (artifact.mime.startsWith("image/")) {
    lines.push(
      "",
      "This image is displayed locally. Use associated numeric summaries; do not claim to have visually inspected it."
    );
  }
  lines.push(
    "",
    mode === "next"
      ? "Return a concise Markdown answer with: what this result suggests, what to inspect next, and whether rerun/refinement is needed."
      : "Return a concise Markdown answer with key interpretation, caveats, and one concrete follow-up."
  );
  return lines.filter((line) => line !== "").join("\n");
}

function artifactModifiedTime(artifact: Artifact): number {
  return Number.isFinite(artifact.modified_time) ? Number(artifact.modified_time) : 0;
}

function artifactPreviewPriority(artifact: Artifact): number {
  const text = `${artifact.path} ${artifact.name}`.toLowerCase();
  let score = 0;
  if (text.includes("/visualisation/") || text.includes("/visualization/")) score += 50;
  if (text.includes("/analysis/")) score += 25;
  if (artifact.mime.startsWith("image/")) score += 25;
  if (/(heatmap|projection|scatter|plot|figure|umap|tsne|pca)/.test(text)) score += 15;
  if (text.includes("landing_pages") || text.includes("geo_")) score -= 80;
  return score;
}

function sortPreviewableArtifacts(artifacts: Artifact[]): Artifact[] {
  return artifacts
    .filter(isPreviewableVisualArtifact)
    .sort(
      (a, b) =>
        artifactPreviewPriority(b) - artifactPreviewPriority(a) ||
        artifactModifiedTime(b) - artifactModifiedTime(a) ||
        b.path.localeCompare(a.path) ||
        a.name.localeCompare(b.name)
    );
}

function uniqueLatestPreviewArtifacts(artifacts: Artifact[]): Artifact[] {
  const seen = new Set<string>();
  return sortPreviewableArtifacts(artifacts).filter((artifact) => {
    const key = artifact.name.toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function pickDefaultArtifact(artifacts: Artifact[]): Artifact | null {
  return (
    pickPrimaryReportArtifact(artifacts) ||
    sortPreviewableArtifacts(artifacts)[0] ||
    [...artifacts]
      .filter((artifact) => !isBackendOnlyArtifact(artifact) && isDelimitedArtifact(artifact))
      .sort((a, b) => artifactModifiedTime(b) - artifactModifiedTime(a))[0] ||
    null
  );
}

function prettyArtifactStem(name: string): string {
  return name
    .replace(/\.[^.]+$/, "")
    .replace(/^cfdna_?/i, "")
    .replace(/^assistant_?/i, "")
    .replace(/__/g, " ")
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase())
    .trim();
}

function artifactDisplayLabel(artifact: Artifact): string {
  if (artifact.name.toLowerCase() === "cfdna_browser_track_comparison_report.md") return "cfDNA browser-track comparison report";
  if (isConsolidatedReportArtifact(artifact)) return "Integrated analysis report";
  if (artifact.mime.startsWith("image/")) return `Figure · ${prettyArtifactStem(artifact.name) || "Visualization"}`;
  if (isDelimitedArtifact(artifact)) return `Table · ${artifact.name}`;
  if (isMarkdownArtifact(artifact)) return `Report note · ${prettyArtifactStem(artifact.name) || "Markdown report"}`;
  return prettyArtifactStem(artifact.name) || artifact.name;
}

function resultsSignature(payload: ResultsPayload): string {
  const artifactSignature = payload.artifacts
    .filter((artifact) => !isBackendOnlyArtifact(artifact))
    .map((artifact) => `${artifact.path}:${artifact.modified_time || 0}:${artifact.size_bytes}`)
    .sort()
    .join("|");
  const evaluationSignature = JSON.stringify({
    evaluation_id: payload.latest_result_evaluation?.evaluation_id || null,
    artifact_set_id: payload.latest_result_evaluation?.artifact_set_id || null,
    qc_status: payload.latest_result_evaluation?.qc_status || null,
    scientific_signal: payload.latest_result_evaluation?.scientific_signal || null,
  });
  return `${artifactSignature}|${evaluationSignature}`;
}

function stableHash(value: string): string {
  let hash = 0;
  for (let index = 0; index < value.length; index += 1) {
    hash = Math.imul(31, hash) + value.charCodeAt(index);
    hash |= 0;
  }
  return Math.abs(hash).toString(36);
}

function createResultsSnapshot(
  payload: ResultsPayload,
  targetSessionId?: string | null,
  selectedPath?: string | null
): ResultsSnapshot {
  const signature = resultsSignature(payload);
  const userFacingCount = buildUserFacingArtifacts(payload.artifacts).length;
  return {
    id: `results-${stableHash(signature)}`,
    createdAt: new Date().toISOString(),
    label: resultsSnapshotLabel(payload),
    artifactCount: userFacingCount,
    signature,
    sessionId: targetSessionId,
    selectedArtifactPath: pickPrimaryReportArtifact(payload.artifacts)?.path || selectedPath || pickDefaultArtifact(payload.artifacts)?.path || null,
    payload,
  };
}

function resultsSnapshotLabel(payload: ResultsPayload, fallbackDate?: string): string {
  const dataset = (payload.source_paths?.[0] || payload.dataset_resolved).split(/[\\/]/).filter(Boolean).pop() || "Results";
  const latest = payload.artifacts.filter((artifact) => !isBackendOnlyArtifact(artifact)).reduce((max, artifact) => Math.max(max, Number(artifact.modified_time || 0)), 0);
  const date = latest ? new Date(latest * 1000) : fallbackDate ? new Date(fallbackDate) : new Date();
  return `${dataset} · ${formatUiDate(date.toISOString())}`;
}

function workflowStatusText(status?: string): string {
  if (!status) return "planned";
  if (status === "next") return "next";
  if (status === "ready") return "ready";
  if (status === "complete" || status === "completed") return "complete";
  if (status === "planned_after_rescan") return "after rescan";
  if (status === "blocked") return "blocked";
  return status.replace(/_/g, " ");
}

function planSnapshotLabel(createdAt: string): string {
  return `Plan · ${new Date(createdAt).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}`;
}

function planStepDetailLine(details: string[]): string {
  const clean = details.map((item) => item.trim()).filter(Boolean);
  return clean.length ? ` — ${clean.join("; ")}` : "";
}

export function buildPlanMarkdown(payload: PlanPayload, fallbackLines: string[] = []): string {
  const workflow = payload.workflow_steps || [];
  const tasks = payload.tasks || [];
  const lines: string[] = [];
  lines.push("# Analysis plan");
  if (payload.goal) lines.push("", `**Goal:** ${payload.goal}`);
  if (payload.joint && payload.source_count) lines.push("", `**Sources:** ${payload.source_count} attached folders.`);
  if (workflow.length) {
    lines.push("", "## Steps");
    for (const [index, step] of workflow.entries()) {
      const status = workflowStatusText(step.runtime_status || step.status);
      const details = [
        `Status: ${status}`,
        step.expected_output ? `Output: ${step.expected_output}` : "",
        step.missing_inputs?.length ? `Needs: ${step.missing_inputs.join(", ")}` : "",
      ];
      lines.push(`${index + 1}. **${step.title}**${planStepDetailLine(details)}`);
    }
  } else if (tasks.length) {
    lines.push("", "## Steps");
    for (const [index, task] of tasks.entries()) {
      const details = [
        `Status: ${task.ready ? "ready" : "blocked"}`,
        task.missing_inputs?.length ? `Needs: ${task.missing_inputs.join(", ")}` : "",
      ];
      lines.push(`${index + 1}. **${task.title}**${planStepDetailLine(details)}`);
    }
  } else if (payload.lines?.length || fallbackLines.length) {
    lines.push("", "## Steps");
    for (const line of payload.lines?.length ? payload.lines : fallbackLines) {
      if (line.trim()) lines.push(`- ${line.trim().replace(/^[-*]\s*/, "")}`);
    }
  }

  const resultDrivenNote = resultDrivenPlanNote(payload);
  if (resultDrivenNote) lines.push("", "## Next focus", resultDrivenNote);
  if (payload.result_evaluation?.main_findings?.length) {
    lines.push("", "## Latest result evidence");
    for (const finding of payload.result_evaluation.main_findings.slice(0, 4)) {
      lines.push(`- ${finding}`);
    }
  }
  return lines.join("\n").trim();
}

function createPlanSnapshot(payload?: PlanPayload | null, fallbackLines: string[] = []): PlanSnapshot | null {
  if (!payload && fallbackLines.length === 0) return null;
  const plan = payload || { lines: fallbackLines };
  const markdown = buildPlanMarkdown(plan, fallbackLines);
  if (!markdown) return null;
  const createdAt = new Date().toISOString();
  const tasks = plan.tasks || [];
  const workflow = plan.workflow_steps || [];
  const recommendedTask = plan.recommended_task_key
    ? tasks.find((task) => task.key === plan.recommended_task_key)
    : undefined;
  const signature = stableHash(JSON.stringify({ plan, fallbackLines }));
  const planVersion = plan.plan_id ? `Plan ${plan.plan_id.replace(/^plan_/, "")}` : planSnapshotLabel(createdAt);
  return {
    id: `plan-${signature}`,
    createdAt,
    label: planVersion,
    stepCount: workflow.length || tasks.length || fallbackLines.filter(Boolean).length,
    recommendedTitle: recommendedTask?.title || null,
    markdown,
    payload: plan,
  };
}

function planHasRunnableWork(payload?: PlanPayload | null): boolean {
  if (!payload) return false;
  const tasks = payload.tasks || [];
  const recommended = payload.recommended_task_key
    ? tasks.find((task) => task.key === payload.recommended_task_key)
    : undefined;
  if (recommended?.ready) return true;
  return (payload.workflow_steps || []).some((step) => {
    const status = String(step.runtime_status || step.status || "").toLowerCase();
    return Boolean(step.ready || status === "next" || status === "ready" || status === "running");
  });
}

function runnableTaskKeyForPlan(payload?: PlanPayload | null): string | null {
  if (!payload) return null;
  const tasks = payload.tasks || [];
  const recommended = payload.recommended_task_key
    ? tasks.find((task) => task.key === payload.recommended_task_key)
    : undefined;
  if (recommended?.ready) return recommended.key;
  const workflowNext = (payload.workflow_steps || []).find((step) => {
    const status = String(step.runtime_status || step.status || "").toLowerCase();
    return Boolean((step.ready || status === "next" || status === "ready") && step.task_key);
  });
  if (workflowNext?.task_key) return workflowNext.task_key;
  return tasks.find((task) => task.ready)?.key || null;
}

type PlanDisplayStep = {
  title: string;
  status: string;
  expectedOutput?: string;
  missingInputs?: string[];
  recommended?: boolean;
};

function planDisplaySteps(payload?: PlanPayload | null): PlanDisplayStep[] {
  if (!payload) return [];
  const workflow = payload.workflow_steps || [];
  if (workflow.length) {
    return workflow.map((step) => ({
      title: step.title,
      status: workflowStatusText(step.runtime_status || step.status),
      expectedOutput: step.expected_output,
      missingInputs: step.missing_inputs,
      recommended: Boolean(step.ready || step.status === "next" || step.runtime_status === "next"),
    }));
  }
  return (payload.tasks || []).map((task) => ({
    title: task.title,
    status: task.ready ? "ready" : "blocked",
    expectedOutput: task.rationale,
    missingInputs: task.missing_inputs,
    recommended: Boolean(task.recommended),
  }));
}

function PlanSnapshotView({ snapshot }: { snapshot: PlanSnapshot }) {
  const payload = snapshot.payload;
  const steps = planDisplaySteps(payload);
  const resultDrivenNote = resultDrivenPlanNote(payload);
  if (!steps.length) return <MarkdownText text={snapshot.markdown} />;
  return (
    <div className="analysis-plan-view">
      <div className="analysis-plan-head">
        <h3>{t("Analysis plan")}</h3>
        {payload.goal ? <p><strong>{t("Goal:")}</strong> {payload.goal}</p> : null}
        {payload.joint && payload.source_count ? <p><strong>{t("Sources:")}</strong> {payload.source_count}{t(" attached folders.")}</p> : null}
      </div>
      <div className="analysis-plan-steps">
        {steps.map((step, index) => (
          <article className={step.recommended ? "recommended" : ""} key={`${step.title}-${index}`}>
            <b>{index + 1}</b>
            <div>
              <div className="analysis-plan-step-title">
                <strong>{step.title}</strong>
                <small>{t(step.status)}</small>
              </div>
              {step.expectedOutput ? <p>{step.expectedOutput}</p> : null}
              {step.missingInputs?.length ? <p className="analysis-plan-step-needs">{t("Needs: ")}{step.missingInputs.join(", ")}</p> : null}
            </div>
          </article>
        ))}
      </div>
      {resultDrivenNote ? (
        <div className="analysis-plan-next-focus">
          <strong>{t("Next focus")}</strong>
          <p>{resultDrivenNote}</p>
        </div>
      ) : null}
      {payload.result_evaluation?.main_findings?.length ? (
        <div className="analysis-plan-next-focus">
          <strong>{t("Latest result evidence")}</strong>
          {payload.result_evaluation.main_findings.slice(0, 4).map((finding, index) => (
            <p key={`finding-${index}`}>{finding}</p>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function buildUserFacingArtifacts(artifacts: Artifact[]): Artifact[] {
  const primaryReport = pickPrimaryReportArtifact(artifacts);
  const selected = new Set<string>();
  const add = (artifact?: Artifact | null) => {
    if (!artifact || selected.has(artifact.path)) return null;
    selected.add(artifact.path);
    return artifact;
  };
  const display: Artifact[] = [];
  const report = add(primaryReport);
  if (report) {
    display.push(report);
  }
  const visualArtifacts = [...artifacts]
    .filter((artifact) => !isBackendOnlyArtifact(artifact))
    .filter(isPreviewableVisualArtifact)
    .sort(
      (a, b) =>
        artifactPreviewPriority(b) - artifactPreviewPriority(a) ||
        artifactModifiedTime(b) - artifactModifiedTime(a) ||
        b.path.localeCompare(a.path)
    );
  const seenVisualNames = new Set<string>();
  for (const artifact of visualArtifacts) {
    const key = artifact.name.toLowerCase();
    if (seenVisualNames.has(key)) continue;
    seenVisualNames.add(key);
    const added = add(artifact);
    if (added) display.push(added);
    if (seenVisualNames.size >= 12) break;
  }
  const tableArtifacts = [...artifacts]
    .filter((artifact) => !isBackendOnlyArtifact(artifact))
    .filter(isDelimitedArtifact)
    .sort(
      (a, b) =>
        artifactPreviewPriority(b) - artifactPreviewPriority(a) ||
        artifactModifiedTime(b) - artifactModifiedTime(a) ||
        b.path.localeCompare(a.path)
    );
  for (const artifact of tableArtifacts.slice(0, 8)) {
    const added = add(artifact);
    if (added) display.push(added);
  }
  for (const artifact of [...artifacts].filter(isPdfArtifact).sort((a, b) => artifactModifiedTime(b) - artifactModifiedTime(a)).slice(0, 8)) {
    const added = add(artifact);
    if (added) display.push(added);
  }
  return display;
}

function sortSkillItems(skills: SkillItem[]): SkillItem[] {
  return [...skills].sort((a, b) => {
    const aUser = a.source === "user" ? 0 : 1;
    const bUser = b.source === "user" ? 0 : 1;
    return aUser - bUser || a.title.localeCompare(b.title) || a.skill_id.localeCompare(b.skill_id);
  });
}

function eventLabel(event: JobEvent): string {
  switch (event.kind) {
    case "phase":
      return event.message || `Phase: ${event.phase || "running"}`;
    case "working_note":
      return (event.lines || []).join(" ");
    case "task_started":
      return `Started: ${event.title || event.task_key}`;
    case "task_completed":
      return `Completed: ${event.title || event.task_key}`;
    case "task_failed":
      return `Blocked: ${event.title || event.task_key}`;
    case "task_cancelled": {
      const checkpoint = event.resume_checkpoint as Record<string, unknown> | undefined;
      const completed = checkpoint ? Number(checkpoint.completed_sample_count || 0) : 0;
      return completed > 0
        ? `Stopped: ${event.title || event.task_key}. ${completed} completed sample output(s) were preserved for resume.`
        : `Stopped: ${event.title || event.task_key}`;
    }
    case "replan_started":
      return `Replanning after ${event.title || event.task_key || event.failed_task_key || "blocker"}`;
    case "workflow_plan":
      return event.plan_id ? `Plan ready: ${String(event.plan_id)}` : "Workflow plan ready";
    case "workflow_replanned":
      return event.plan_id ? `Replanned: ${String(event.plan_id)}` : "Workflow replanned";
    case "workflow_idle":
      return String(event.message || "Workflow reached a safe stopping point");
    case "run_recorded":
      return event.run_id ? `Run recorded: ${String(event.run_id)}` : "Run recorded in ledger";
    case "result_evaluated":
      return event.evaluation_id
        ? `Result evaluated: ${String(event.evaluation_id)}`
        : `Result evaluated: ${String(event.qc_status || "reviewed")}`;
    case "workflow_completed":
      return "Workflow complete";
    case "source_started":
      return `Source started: ${String(event.name || event.source_id || "dataset")}`;
    case "source_finished":
      return `Source finished: ${String(event.name || event.source_id || "dataset")}`;
    case "autopilot_finished":
      return `Autopilot ${String(event.completion_status || "finished")}`;
    case "joint_autopilot_finished":
      return `Joint autopilot ${String(event.completion_status || "finished")}`;
    case "task_run_finished":
      return `Analysis step ${String(event.completion_status || "finished")}`;
    case "job_status":
      return `Job ${event.status}`;
    case "done":
      return `Job ${event.job_status}`;
    case "progress":
      if (String(event.payload?.stage || "") === "rollback") {
        return String(event.payload?.message || "Rolled back partial outputs before retry");
      }
      return String(event.payload?.message || event.payload?.stage || "Progress update");
    default:
      return String(event.message || event.kind || "event");
  }
}

function latestWorkflowSteps(events: JobEvent[], plan?: PlanPayload | null): WorkflowStep[] {
  const fromEvent = [...events]
    .reverse()
    .find((event) =>
      (
        event.kind === "workflow_plan" ||
        event.kind === "workflow_replanned" ||
        event.kind === "workflow_completed" ||
        event.kind === "task_started" ||
        event.kind === "task_completed" ||
        event.kind === "task_failed" ||
        event.kind === "task_cancelled"
      ) &&
      Array.isArray(event.workflow_steps)
    )
    ?.workflow_steps;
  if (fromEvent?.length) return fromEvent;
  return plan?.workflow_steps || [];
}

function workflowStatusLabel(status?: string): string {
  const normalized = String(status || "planned").replace(/_/g, " ");
  return {
    next: "next",
    ready: "ready",
    running: "running",
    completed: "done",
    complete: "done",
    failed: "blocked",
    blocked: "blocked",
    planned_after_rescan: "planned",
  }[String(status || "")] || normalized;
}

function workflowStatusTone(status?: string): string {
  const value = String(status || "");
  if (value === "running" || value === "next") return "running";
  if (value === "completed" || value === "complete") return "complete";
  if (value === "failed" || value === "blocked") return "blocked";
  if (value === "ready") return "ready";
  return "planned";
}

function eventNumber(event: JobEvent, key: string): number | null {
  const value = event[key];
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) return Number(value);
  return null;
}

function eventStringList(event: JobEvent, key: string): string[] {
  const value = event[key];
  if (!Array.isArray(value)) return [];
  return value.map((item) => String(item || "").trim()).filter(Boolean);
}

function eventArtifactCounts(event: JobEvent): Record<string, unknown> {
  const direct = event.artifact_counts;
  if (direct && typeof direct === "object" && !Array.isArray(direct)) return direct as Record<string, unknown>;
  const evaluation = event.result_evaluation;
  if (evaluation && typeof evaluation === "object" && !Array.isArray(evaluation)) {
    const nested = (evaluation as Record<string, unknown>).artifact_counts;
    if (nested && typeof nested === "object" && !Array.isArray(nested)) return nested as Record<string, unknown>;
  }
  return {};
}

function artifactCountLabel(counts: Record<string, unknown>, key: string, singular: string, plural: string): string | null {
  const raw = counts[key];
  const value = typeof raw === "number" ? raw : typeof raw === "string" ? Number(raw) : 0;
  if (!Number.isFinite(value) || value <= 0) return null;
  return `${value} ${value === 1 ? singular : plural}`;
}

function isActiveJobStatus(status?: string): boolean {
  return status === "queued" || status === "running" || status === "cancelling" || status === "force_stopping";
}

function jobResultToFinishedEvent(job: JobSummaryPayload): JobEvent | null {
  const result = job.result;
  if (!result || typeof result !== "object" || Array.isArray(result)) return null;
  if (job.kind === "task") return { kind: "task_run_finished", ...result };
  const isJoint = "source_payloads" in result || "source_count" in result;
  return { kind: isJoint ? "joint_autopilot_finished" : "autopilot_finished", ...result };
}

const MAX_LIVE_RUN_EVENTS = 240;

function latestEventOfKind(events: JobEvent[], kinds: string[]): JobEvent | null {
  const wanted = new Set(kinds);
  return [...events].reverse().find((event) => wanted.has(String(event.kind || ""))) || null;
}

function appendLiveRunEvent(events: JobEvent[], event: JobEvent): JobEvent[] {
  const next = [...events, event];
  if (next.length <= MAX_LIVE_RUN_EVENTS) return next;
  const tail = next.slice(-MAX_LIVE_RUN_EVENTS);
  const keep = new Set<JobEvent>(tail);
  [
    latestEventOfKind(next, ["workflow_plan", "workflow_replanned", "workflow_completed", "workflow_idle"]),
    latestEventOfKind(next, ["autopilot_finished", "joint_autopilot_finished", "task_run_finished"]),
    latestEventOfKind(next, ["task_started", "task_completed", "task_failed", "task_cancelled"]),
    latestEventOfKind(next, ["result_evaluated"]),
    latestEventOfKind(next, ["job_status"]),
    latestEventOfKind(next, ["error", "message"]),
  ].forEach((important) => {
    if (important) keep.add(important);
  });
  return next.filter((item) => keep.has(item));
}

function compactCompletedRunEvents(events: JobEvent[]): JobEvent[] {
  const keep = new Set<JobEvent>();
  [
    latestEventOfKind(events, ["autopilot_finished", "joint_autopilot_finished", "task_run_finished"]),
    latestEventOfKind(events, ["workflow_completed", "workflow_idle"]),
    latestEventOfKind(events, ["error", "message"]),
    latestEventOfKind(events, ["done"]),
  ].forEach((event) => {
    if (event) keep.add(event);
  });
  return events.filter((event) => keep.has(event));
}

function basename(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() || path;
}

function formatRunExecutionBrief(event: JobEvent): string {
  const isJoint = event.kind === "joint_autopilot_finished";
  const isSingleTask = event.kind === "task_run_finished";
  const status = String(event.completion_status || event.status || "completed").replace(/_/g, " ");
  const sourceCount = eventNumber(event, "source_count");
  const executedCount = eventNumber(event, "executed_task_count");
  const failedCount = eventNumber(event, "failed_task_count");
  const topFindings = eventStringList(event, "top_findings");
  const nextActions = eventStringList(event, "next_actions");
  const resultFindings = eventStringList(event, "result_main_findings");
  const resultFollowups = eventStringList(event, "result_recommended_followups");
  const reportPath = String(event.report_path || "").trim();
  const checkpointSummary = String(event.checkpoint_summary || "").trim();
  const artifactCounts = eventArtifactCounts(event);
  const outputBits = [
    artifactCountLabel(artifactCounts, "figures", "figure", "figures"),
    artifactCountLabel(artifactCounts, "tables", "table", "tables"),
    artifactCountLabel(artifactCounts, "reports", "report", "reports"),
  ].filter(Boolean);
  const parts = [`${isSingleTask ? "Analysis step" : isJoint ? "Joint source-aware run" : "Autopilot run"} ${status}.`];
  if (sourceCount !== null) parts.push(`${sourceCount} source${sourceCount === 1 ? "" : "s"} reviewed.`);
  if (executedCount !== null) parts.push(`${executedCount} task${executedCount === 1 ? "" : "s"} completed.`);
  if (failedCount !== null) {
    parts.push(failedCount > 0 ? `${failedCount} task${failedCount === 1 ? "" : "s"} need follow-up.` : "No task blockers were reported.");
  }
  if (checkpointSummary) parts.push(`Checkpoint: ${checkpointSummary}`);
  if (outputBits.length) parts.push(`Outputs: ${outputBits.join(", ")}.`);
  if (topFindings[0] || resultFindings[0]) parts.push(`Key finding: ${topFindings[0] || resultFindings[0]}`);
  if (nextActions[0] || resultFollowups[0]) parts.push(`Next: ${nextActions[0] || resultFollowups[0]}`);
  if (reportPath) parts.push(`Report: ${basename(reportPath)}.`);
  return parts.join(" ");
}

function reasoningBrief(event: JobEvent): string {
  switch (event.kind) {
    case "phase":
      return `Switching context: ${event.phase || event.message || "next workflow phase"}.`;
    case "working_note": {
      const note = (event.lines || []).join(" ").trim();
      return note ? `Interpreting outputs: ${note}` : "Reviewing intermediate outputs before choosing the next step.";
    }
    case "task_started":
      return `Starting ${event.title || event.task_key} because it is currently actionable.`;
    case "progress":
      if (String(event.payload?.stage || "") === "rollback") {
        return "A failed attempt produced partial outputs; those files were moved aside before retrying or replanning.";
      }
      return `Checking progress: ${String(event.payload?.message || event.payload?.stage || "the running task is reporting an update")}.`;
    case "task_completed":
      return `Validated completion of ${event.title || event.task_key}; folding its outputs into the run state.`;
    case "task_failed":
      return `Found a blocker in ${event.title || event.task_key}; preserving the failure and continuing only safe follow-ups.`;
    case "replan_started":
      return "A step hit a blocker; the agent is rescanning outputs and rebuilding the remaining workflow without waiting for manual intervention.";
    case "workflow_plan":
      return event.plan_id
        ? `Created ${String(event.plan_id)} from the current scan, skill workflows, and available result evidence.`
        : "The workflow has been expanded into multiple planned steps before execution.";
    case "workflow_replanned":
      return event.plan_id
        ? `Replanned as ${String(event.plan_id)} from the latest outputs and blockers; execution will continue with safe remaining steps.`
        : "The workflow was updated from the latest outputs and blockers; execution will continue with the safe remaining steps.";
    case "workflow_idle":
      return String(event.message || "No additional safe executable task is available right now.");
    case "run_recorded":
      return `Recorded this task in the run ledger${event.run_id ? ` as ${String(event.run_id)}` : ""}; expected outputs can now be audited.`;
    case "result_evaluated": {
      const signal = String(event.scientific_signal || "current outputs").replace(/_/g, " ");
      const qc = String(event.qc_status || "reviewed").replace(/_/g, " ");
      const finding = textList(event.main_findings, 1)[0];
      return finding
        ? `Evaluated results: ${signal}, QC ${qc}. ${finding}`
        : `Evaluated results: ${signal}, QC ${qc}.`;
    }
    case "workflow_completed":
      return "The workflow completed and the final report was folded into the refreshed results.";
    case "source_started":
      return `Switching to source ${String(event.name || event.source_id || "dataset")} and running its own safe workflow before merging results.`;
    case "source_finished":
      return `Finished a source-level pass; its outputs will be kept traceable in the joint report.`;
    case "autopilot_finished":
    case "joint_autopilot_finished":
    case "task_run_finished":
    case "done":
      return "Condensing the run into a short execution brief and refreshing available artifacts.";
    default:
      return event.message ? `Noted: ${event.message}` : "Waiting for the next observable workflow signal.";
  }
}

function resultDrivenPlanNote(plan?: PlanPayload | null): string {
  if (plan?.why_this_plan_is_new) return plan.why_this_plan_is_new;
  const note = plan?.notes?.find((item) => item.toLowerCase().startsWith("result-driven next step:"));
  return note ? note.replace(/^Result-driven next step:\s*/i, "").trim() : "";
}

function newConversationId() {
  return `chat-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function workspaceName(path: string): string {
  const parts = path.split(/[\\/]/).filter(Boolean);
  return parts[parts.length - 1] || path || "Dataset";
}

function sourceScopeLabel(sources: DatasetSource[]): string {
  if (!sources.length) return t("No sources");
  return `${uiCount(sources.length, "{count} source", "{count} sources")} · ${t(sources.length === 1 ? "single" : "joint")}`;
}

function normalizedPath(path?: string | null): string {
  return String(path || "").trim().replace(/[\\/]+$/, "");
}

function pathMatchesWorkspace(path?: string | null, workspacePath?: string | null): boolean {
  const candidate = normalizedPath(path);
  const workspace = normalizedPath(workspacePath);
  if (!candidate || !workspace) return false;
  return candidate === workspace || candidate.startsWith(`${workspace}/`) || workspace.startsWith(`${candidate}/`);
}

function displaySourcesForUi(sources: DatasetSource[]): DisplayDatasetSource[] {
  if (sources.length === 0) return [];
  const detectedRoots = Array.from(
    new Set(
      sources
        .map((source) => normalizedPath(source.detected_from))
        .filter(Boolean)
    )
  );
  if (detectedRoots.length === 1) {
    const root = detectedRoots[0];
    return [
      {
        source_id: `display:${root}`,
        name: workspaceName(root),
        path: root,
        origin: "manual",
        detected_from: null,
        display_group: true,
        children: sources,
        notes: [`Liquid Agent detected ${sources.length} internal analyzable area${sources.length === 1 ? "" : "s"} inside this workspace.`],
      },
    ];
  }
  return sources;
}

function scanSummaryMessage(payload: ScanPayload | undefined, workspacePath: string, sourceCount: number): string {
  const profile = payload?.profile || {};
  const scanned = Number(profile.scanned_file_count || 0);
  const metadata = metadataProfileFromPayload(profile);
  const lines = [
    `Attached and scanned **${workspaceName(workspacePath)}**.`,
    sourceCount > 1
      ? `I found ${sourceCount} internal analyzable area${sourceCount === 1 ? "" : "s"} inside this folder. I will keep them traceable internally, but the workspace is shown as one source so the interface stays clear.`
      : "The workspace is ready as a single source.",
    scanned > 0 ? `Scanned files: **${scanned}**.` : "",
    metadata?.available
      ? `Metadata: **${metadata.label_col || "label"}**, ${metadataModeLabel(metadata.supervision_mode)}, coverage ${metadataPercent(metadata.coverage)}.`
      : "No active label metadata was selected during the first scan.",
    "No plan has been started yet. Ask a question, or type `/plan` when you want me to propose the first runnable analysis plan.",
  ];
  return lines.filter(Boolean).join("\n\n");
}

function compactPath(path?: string | null): string {
  const clean = String(path || "").trim();
  if (!clean) return "";
  if (clean.length <= 68) return clean;
  return `...${clean.slice(-65)}`;
}

function metadataProfileFromPayload(profile?: Record<string, unknown> | null): MetadataProfilePayload | null {
  const raw = profile?.metadata_profile;
  if (!raw || typeof raw !== "object") return null;
  return raw as MetadataProfilePayload;
}

function metadataPercent(value?: number): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "0%";
  return `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`;
}

function metadataModeLabel(mode?: string): string {
  const clean = String(mode || "unsupervised").replace(/_/g, " ");
  if (clean === "supervised") return "supervised-ready";
  if (clean === "grouped") return "grouped analysis";
  if (clean === "ignored") return "ignored";
  return clean;
}

function compactIdentifier(value?: string | null): string {
  const text = String(value || "").trim();
  if (!text) return "";
  return text.replace(/_/g, " ");
}


function textList(value?: unknown, limit = 4): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => String(item || "").trim()).filter(Boolean).slice(0, limit);
}



function resultEvaluationFromEvent(event?: JobEvent | null): ResultEvaluation | null {
  if (!event || event.kind !== "result_evaluated") return null;
  return {
    evaluation_id: typeof event.evaluation_id === "string" ? event.evaluation_id : null,
    ledger_path: typeof event.ledger_path === "string" ? event.ledger_path : null,
    scientific_signal: typeof event.scientific_signal === "string" ? event.scientific_signal : undefined,
    qc_status: typeof event.qc_status === "string" ? event.qc_status : undefined,
    main_findings: textList(event.main_findings, 4),
    recommended_followups: textList(event.recommended_followups, 4),
  };
}

function compactPlanPayload(plan?: PlanPayload | null): PlanPayload | undefined {
  if (!plan) return undefined;
  return {
    ...plan,
    skills_used: (plan.skills_used || []).slice(0, 6).map((skill) => ({
      skill_id: skill.skill_id,
      title: skill.title,
      matched_triggers: textList(skill.matched_triggers, 6),
      workflow_steps: textList(skill.workflow_steps, 8),
      quality_checks: textList(skill.quality_checks, 8),
    })),
    result_evaluation: compactResultEvaluation(plan.result_evaluation),
  };
}

function sanitizeScanPayload(payload?: ScanPayload | null): ScanPayload | null {
  if (!payload) return null;
  return {
    ...payload,
    plan: compactPlanPayload(payload.plan),
    ledger: compactLedgerSummary(payload.ledger),
  };
}

function scanPayloadFromSessionInfo(session?: SessionInfo | null): ScanPayload | null {
  if (!session || !(session.plan || session.profile || session.plan_lines?.length)) return null;
  return sanitizeScanPayload({
    profile: session.profile || undefined,
    plan: compactPlanPayload(session.plan),
    plan_lines: session.plan_lines || [],
    session,
  });
}

function isNearScrollBottom(element: HTMLElement, threshold = 96): boolean {
  return element.scrollHeight - element.scrollTop - element.clientHeight < threshold;
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error || new Error(`Could not read ${file.name}`));
    reader.readAsDataURL(file);
  });
}

function AgentConsole() {
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [promptDraft, setPromptDraft] = useState("");
  const [newChatOpen, setNewChatOpen] = useState(false);
  const [folderPicker, setFolderPicker] = useState<"chat" | "source" | "conversation" | null>(null);
  const [llmOpen, setLlmOpen] = useState(false);
  const [localModelsOpen, setLocalModelsOpen] = useState(false);
  const [llmMenuOpen, setLlmMenuOpen] = useState(false);
  const [llmManageMode, setLlmManageMode] = useState(false);
  const [selectedLlm, setSelectedLlm] = useState<LlmChoice>(DEFAULT_LLM);
  const [llmKeyDraft, setLlmKeyDraft] = useState("");
  const [llmKeyNameDraft, setLlmKeyNameDraft] = useState("");
  const [llmKeyEditId, setLlmKeyEditId] = useState<string | null>(null);
  const [llmKeyFormOpen, setLlmKeyFormOpen] = useState(false);
  const [llmKeyError, setLlmKeyError] = useState("");
  const modelMenuTriggerRef = useRef<HTMLButtonElement>(null);
  const llmKeyNameRef = useRef<HTMLInputElement>(null);
  const [llmConfig, setLlmConfig] = useState<LlmConfigPayload | null>(null);
  const [localCatalog, setLocalCatalog] = useState<LocalCatalog | null>(null);
  const llmChoices: LlmChoice[] = (llmConfig?.model_choices || [DEFAULT_LLM]).map((choice) => ({ ...choice, provider: choice.provider || "openai" }));
  const reviewedLocalIds = new Set((localCatalog?.models || []).map(model => model.id));
  const standardLlmMenuChoices = llmChoices.filter(choice => choice.provider !== "local" || !reviewedLocalIds.has(choice.model));
  const localMenuModels = (localCatalog?.models || []).filter(model => model.installed || ["preparing", "downloading", "paused", "finalizing", "cancelling", "failed"].includes(model.status));
  const currentProvider = session?.llm_provider || String(llmConfig?.status?.provider || "openai");
  const modelSelection = session?.llm_model_selection || String(llmConfig?.status?.model_selection || "auto");
  const selectedModelChoice = llmChoices.find(choice => choice.provider === currentProvider && choice.model === modelSelection);
  const selectedModelLabel = currentProvider === "none" ? t("Select a model") : currentProvider === "local" && !selectedModelChoice
    ? `${modelSelection} · ${t("Unavailable")}`
    : selectedModelChoice ? llmChoiceName(selectedModelChoice) : session?.llm_model || String(llmConfig?.status?.model || "OpenAI GPT");
  const keyMissing = llmConfig && (currentProvider === "openai" || currentProvider === "gemini") &&
    !llmConfig.providers?.[currentProvider]?.api_key_configured &&
    !(llmConfig.status?.provider === currentProvider && llmConfig.status.api_key_configured);
  const modelStatusLabel = !session && !llmConfig ? t("Loading model…") : currentProvider === "none" ? t("No model selected") :
    keyMissing ? t("{provider} · API key required", { provider: currentProvider === "openai" ? "OpenAI" : "Gemini" }) :
    `${currentProvider} · ${currentProvider === "local" ? selectedModelLabel : session?.llm_model || llmConfig?.status?.model || modelSelection}`;
  const [manualDatasetPath, setManualDatasetPath] = useState("");
  const [datasetBindOpen, setDatasetBindOpen] = useState(false);
  const [datasetBindConversationId, setDatasetBindConversationId] = useState<string | null>(null);
  const [datasetPathDraft, setDatasetPathDraft] = useState("");
  const [sourcePathDraft, setSourcePathDraft] = useState("");
  const [sourcesOpen, setSourcesOpen] = useState(true);
  const [skillsOpen, setSkillsOpen] = useState(false);
  const [skillLibrary, setSkillLibrary] = useState<SkillLibraryPayload | null>(null);
  const [selectedSkillKey, setSelectedSkillKey] = useState<string | null>(null);
  const [loadedSkill, setLoadedSkill] = useState<{ key: string; body: string; references: string[]; reference?: string } | null>(null);
  const [skillPreviewOpen, setSkillPreviewOpen] = useState(false);
  const [skillPreviewError, setSkillPreviewError] = useState("");
  const skillLoadVersion = useRef(0);
  const skillCloseRef = useRef<HTMLButtonElement>(null);
  const skillTriggerRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (!skillPreviewOpen) return;
    skillCloseRef.current?.focus({ preventScroll: true });
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape" && !document.querySelector('dialog[open], [role="dialog"]')) {
        setSkillPreviewOpen(false);
        skillTriggerRef.current?.focus({ preventScroll: true });
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [skillPreviewOpen]);
  const [skillNoteDraft, setSkillNoteDraft] = useState("");
  const [skillMemoryType, setSkillMemoryType] = useState<"professional" | "personal">("professional");
  const [skillSourceDraft, setSkillSourceDraft] = useState("");
  const [skillStatus, setSkillStatus] = useState("");
  const [scanResult, setScanResult] = useState<ScanPayload | null>(null);
  const [planSnapshot, setPlanSnapshot] = useState<PlanSnapshot | null>(null);
  const [rightPanelMode, setRightPanelMode] = useState<"results" | "plan">("results");
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<JobStatus>("");
  const [jobHeartbeatMessage, setJobHeartbeatMessage] = useState("");
  const [runCancelRequested, setRunCancelRequested] = useState(false);
  const [runForceStopAvailable, setRunForceStopAvailable] = useState(false);
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [results, setResults] = useState<ResultsPayload | null>(null);
  const [resultsSessionId, setResultsSessionId] = useState<string | null>(null);
  const [resultsHistory, setResultsHistory] = useState<ResultsSnapshot[]>([]);
  const [activeResultsSnapshotId, setActiveResultsSnapshotId] = useState<string | null>(null);
  const [manualResultsSnapshotId, setManualResultsSnapshotId] = useState<string | null>(null);
  const [pendingResultsDeleteId, setPendingResultsDeleteId] = useState<string | null>(null);
  const [selectedArtifact, setSelectedArtifact] = useState<Artifact | null>(null);
  const [dropletReview, setDropletReview] = useState<{ conversationId: string; sessionId: string; artifactId: string } | null>(null);
  const [preferredReportArtifact, setPreferredReportArtifact] = useState<Artifact | null>(null);
  const [resultsReportMode, setResultsReportMode] = useState(false);
  const [filePreview, setFilePreview] = useState<FilePreview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorHovered, setErrorHovered] = useState(false);
  const [sourceError, setSourceError] = useState<string | null>(null);
  const [sourceErrorHovered, setSourceErrorHovered] = useState(false);
  const [restoringWorkspacePath, setRestoringWorkspacePath] = useState<string | null>(null);
  const [assistantPending, setAssistantPending] = useState(false);
  const [agentProgress, setAgentProgress] = useState("");
  const [agentCanSteer, setAgentCanSteer] = useState(false);
  const agentJobRef = useRef<string | null>(null);
  const [resultsOpen, setResultsOpen] = useState(true);
  const [traceOpen, setTraceOpen] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [selectingTasks, setSelectingTasks] = useState(false);
  const [selectedTaskIds, setSelectedTaskIds] = useState<string[]>([]);
  const [linkingTasks, setLinkingTasks] = useState(false);
  const [trashedConversations, setTrashedConversations] = useState<TrashedConversation[]>([]);
  const [trashOpen, setTrashOpen] = useState(false);
  const sessionCreationRef = useRef<{ id: string | null; promise: Promise<SessionInfo | undefined> } | null>(null);
  const conversationIdentityRef = useRef<string | null>(null);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const skillReviews = useSkillReviews(activeConversationId, assistantPending, messages);
  const pendingSkillReviews = skillReviews.items.filter(p => p.hunks.some(h => h.status === 'pending'));
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [activeWorkspaceId, setActiveWorkspaceId] = useState<string | null>(null);
  // Read preferences before the first paint, not in the conversation restore
  // effect: that would first render defaults and animate into different widths.
  const [initialLayout] = useState(() => {
    const width = typeof window === "undefined" ? 1440 : window.innerWidth;
    let saved: {leftWidth?: unknown; rightWidth?: unknown; leftCollapsed?: unknown} = {};
    try {
      const parsed = JSON.parse(window.localStorage.getItem(UI_STATE_KEY) || "null");
      if (parsed && typeof parsed === "object") saved = parsed;
    } catch { /* Missing or unavailable storage uses the normal default layout. */ }
    const left = normalizeLeftPanelWidth(saved.leftWidth, width);
    return {left, right: normalizeRightPanelWidth(saved.rightWidth, width, left), collapsed: Boolean(saved.leftCollapsed)};
  });
  const [leftWidth, setLeftWidth] = useState(initialLayout.left);
  const [leftCollapsed, setLeftCollapsed] = useState(initialLayout.collapsed);
  const [rightWidth, setRightWidth] = useState(initialLayout.right);
  const [viewportWidth, setViewportWidth] = useState(() => (typeof window === "undefined" ? 1440 : window.innerWidth));
  const [isComposing, setIsComposing] = useState(false);
  const [editingIndex, setEditingIndex] = useState<number | null>(null);
  const [editingDraft, setEditingDraft] = useState("");
  const [attachmentDrafts, setAttachmentDrafts] = useState<AttachmentDraft[]>([]);
  const [attachmentError, setAttachmentError] = useState("");
  const pendingAttachments = useRef({generation: 0, images: 0, files: 0, bytes: 0});
  const attachmentDraftsRef=useRef(attachmentDrafts);
  attachmentDraftsRef.current=attachmentDrafts;
  const [showJumpToBottom, setShowJumpToBottom] = useState(false);
  const [dismissedArtifactPaths, setDismissedArtifactPaths] = useState<string[]>([]);
  const [filePreviewLoadingPath, setFilePreviewLoadingPath] = useState<string | null>(null);
  const [filePreviewError, setFilePreviewError] = useState<string | null>(null);
  const messageAbortRef = useRef<AbortController | null>(null);
  const runningTurnsRef = useRef(new Map<string, {controller: AbortController; progress: string; jobId: string | null; ready: boolean}>());
  const llmSwitcherRef = useRef<HTMLDivElement | null>(null);
  const conversationScrollRef = useRef<HTMLDivElement | null>(null);
  const conversationEndRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const attachmentGenerationRef = useRef(0);
  useEffect(() => {
    attachmentGenerationRef.current += 1;
    setAttachmentDrafts([]);setAttachmentError("");
    if (fileInputRef.current) fileInputRef.current.value = "";
  }, [activeConversationId]);
  const sourcePathInputRef = useRef<HTMLInputElement | null>(null);
  const shouldStickToBottomRef = useRef(true);
  const forceScrollToBottomRef = useRef(false);
  const programmaticScrollUntilRef = useRef(0);
  const previousMessageCountRef = useRef(0);
  const restoredRef = useRef(false);
  const [uiStateHydrated, setUiStateHydrated] = useState(false);
  const restoredWorkspaceSessionRef = useRef<string | null>(null);
  const runSummaryAppendedRef = useRef(false);
  const filePreviewRequestRef = useRef(0);
  const autoPreviewAttemptRef = useRef("");
  const resultsApplyVersionRef = useRef(0);
  const manualResultsSnapshotSelectionRef = useRef(false);
  const selectedArtifactPathRef = useRef<string | null>(null);
  const suppressArtifactSelectionUntilRef = useRef(0);
  const currentJobIdRef = useRef<string | null>(null);
  const currentJobConfirmedRef = useRef(false);
  const completedJobIdsRef = useRef<Set<string>>(new Set());
  const forceStopTimerRef = useRef<number | null>(null);
  const forceStopAutoTimerRef = useRef<number | null>(null);
  const deletedConversationIdsRef = useRef<Set<string>>(new Set());

  const {tasks: taskActivity, unreadConversationIds, watchTask, markRead} = useTaskActivity(activeConversationId);
  const [startingTurnIds, setStartingTurnIds] = useState<string[]>([]);
  const activeTurnStarting = Boolean(activeConversationId && startingTurnIds.includes(activeConversationId));
  const runningConversationIds = new Set([...startingTurnIds, ...taskActivity.map(task => task.conversation_id)]);
  const runningSourcePaths = taskActivity.filter(task => task.conversation_id === activeConversationId).flatMap(task => task.source_paths);
  const sourceIsRunning = (source: DisplayDatasetSource) => runningSourcePaths.some(path =>
    [source.path, ...(source.children || []).map(child => child.path)].some(candidate => pathMatchesWorkspace(path, candidate))
  ) || Boolean(activeConversationId && startingTurnIds.includes(activeConversationId));
  const sessionId = session?.session_id;
  const dataSources = session?.data_sources || [];
  const displayDataSources = useMemo(() => displaySourcesForUi(dataSources), [dataSources]);
  const displaySourceLabel = sourceScopeLabel(displayDataSources);
  const displaySourcePath = displayDataSources[0]?.path || session?.active_path || "";
  const isRestoringWorkspace = Boolean(restoringWorkspacePath);
  const hasDatasetContext = Boolean(session?.active_path || dataSources.length > 0);
  const isSourcePlanBusy = isRestoringWorkspace || busy === "add-source" || busy === "scan";
  const runIsActive = Boolean(jobId && (jobStatus === "queued" || jobStatus === "running" || jobStatus === "cancelling" || jobStatus === "force_stopping"));
  const interactionLocked = assistantPending || runIsActive;
  const isAnyBusy = isSourcePlanBusy || busy !== null || interactionLocked;
  const sessionScanSnapshot = scanPayloadFromSessionInfo(session);
  const visibleScanResult = hasDatasetContext ? (scanResult?.plan ? scanResult : sessionScanSnapshot || scanResult) : null;
  const metadataProfile =
    metadataProfileFromPayload(visibleScanResult?.profile || null) ||
    metadataProfileFromPayload(session?.profile || null);
  const metadataClasses = metadataProfile?.label_classes || {};
  const metadataClassText = Object.entries(metadataClasses)
    .slice(0, 4)
    .map(([label, count]) => `${label}: ${count}`)
    .join(" · ");
  const isJointSession = displayDataSources.length > 1;
  const planLines = visibleScanResult?.plan?.lines || visibleScanResult?.plan_lines || [];
  const tasks = visibleScanResult?.plan?.tasks || [];
  const workflowSteps = latestWorkflowSteps(events, visibleScanResult?.plan);
  const activePlanSnapshot =
    planSnapshot ||
    createPlanSnapshot(visibleScanResult?.plan || null, planLines) ||
    null;
  const resultsExpanded = rightPanelMode === "results";
  const planExpanded = rightPanelMode === "plan";
  const planIsLoading = Boolean(hasDatasetContext && isSourcePlanBusy && tasks.length === 0 && planLines.length === 0 && workflowSteps.length === 0);
  const activePlanHasRunnableWork = planHasRunnableWork(activePlanSnapshot?.payload || null);
  const canRunAnalysis = Boolean(sessionId && activePlanSnapshot && activePlanHasRunnableWork && hasDatasetContext && !isAnyBusy);
  const visibleRunEvents = events.filter((event) => event.kind !== "job_status" && event.kind !== "done");
  const reasoningFeed = visibleRunEvents.slice(-1);
  const finalRunEvent = [...events].reverse().find((event) => event.kind === "autopilot_finished" || event.kind === "joint_autopilot_finished" || event.kind === "task_run_finished");
  const showRunProgressPanels = Boolean(visibleRunEvents.length > 0 && runIsActive);
  const executionBrief =
    (finalRunEvent ? formatRunExecutionBrief(finalRunEvent) : "") ||
    [...events].reverse().find((event) => event.summary_excerpt)?.summary_excerpt ||
    session?.last_result_excerpt ||
    "";
  const showTransientExecutionBrief = Boolean(executionBrief && runIsActive);
  const showReasoningBrief = Boolean(reasoningFeed.length > 0 && runIsActive);
  const activeResultsSnapshot = useMemo(
    () => {
      const manualSnapshot = manualResultsSnapshotId
        ? resultsHistory.find((snapshot) => snapshot.id === manualResultsSnapshotId) || null
        : null;
      return manualSnapshot || resultsHistory[0] || null;
    },
    [manualResultsSnapshotId, resultsHistory]
  );
  const displayResults = activeResultsSnapshot?.payload || results;
  const latestResultEvaluationEvent = useMemo(
    () => resultEvaluationFromEvent([...events].reverse().find((event) => event.kind === "result_evaluated") || null),
    [events]
  );
  const displayLedger = visibleScanResult?.ledger || displayResults?.ledger || null;
  // The result receipt owns its history. An earlier scan can still report zero after a successful run.
  const resultLedger = displayResults?.ledger || (manualResultsSnapshotId ? null : visibleScanResult?.ledger);
  const displayResultEvaluation = displayResults?.latest_result_evaluation || (manualResultsSnapshotId ? null :
    visibleScanResult?.plan?.result_evaluation || latestResultEvaluationEvent);
  const evaluationId = displayResultEvaluation?.evaluation_id || displayResultEvaluation?.artifact_set_id || resultLedger?.latest_result_evaluation_id;
  const ledgerCounts = [
    resultLedger?.plan_count ? uiCount(resultLedger.plan_count, "{count} plan", "{count} plans") : "",
    resultLedger?.run_count ? uiCount(resultLedger.run_count, "{count} run", "{count} runs") : "",
    resultLedger?.result_evaluation_count ? uiCount(resultLedger.result_evaluation_count, "{count} evaluation", "{count} evaluations") : "",
  ].filter(Boolean);
  const resultHistoryTitle = displayResultEvaluation || evaluationId || resultLedger?.result_evaluation_count ? t("Result evaluation") : t("Analysis history");
  const displayPlanHistory = (displayLedger?.plan_history || []).filter(
    (item) => item.plan_id !== activePlanSnapshot?.payload.plan_id
  );
  const displayResultFindings = textList(displayResultEvaluation?.main_findings, 4);
  const displayResultFollowups = textList(displayResultEvaluation?.recommended_followups, 4);
  const displayMinimumContract = (displayResultEvaluation?.minimum_output_contract || []).slice(0, 4);
  // A restored conversation can have a fresh session before its sources are attached.
  // Preview only through a session that actually returned these results.
  const displayResultsSessionId = activeResultsSnapshot?.sessionId || resultsSessionId;
  const rawUserFacingArtifacts = useMemo(() => buildUserFacingArtifacts(displayResults?.artifacts || []), [displayResults]);
  const dismissedArtifactPathSet = useMemo(() => new Set(dismissedArtifactPaths), [dismissedArtifactPaths]);
  const userFacingArtifacts = useMemo(
    () => rawUserFacingArtifacts.filter((artifact) => !dismissedArtifactPathSet.has(artifact.path)),
    [dismissedArtifactPathSet, rawUserFacingArtifacts]
  );
  const browsableResultArtifacts = useMemo(
    () => userFacingArtifacts.filter((artifact) => !isReportTextArtifact(artifact)),
    [userFacingArtifacts]
  );
  const visualArtifacts = useMemo(
    () => uniqueLatestPreviewArtifacts(browsableResultArtifacts).slice(0, 12),
    [browsableResultArtifacts]
  );
  const tableArtifacts = useMemo(
    () =>
      browsableResultArtifacts
        .filter(isDelimitedArtifact)
        .sort((a, b) => artifactModifiedTime(b) - artifactModifiedTime(a))
        .slice(0, 8),
    [browsableResultArtifacts]
  );
  const publicationArtifacts = useMemo(() => browsableResultArtifacts.filter(artifact =>
    isPdfArtifact(artifact) || artifact.name.toLowerCase().endsWith(".svg")), [browsableResultArtifacts]);
  const displayResultItemCount = userFacingArtifacts.length;
  const activeResultsSignature = useMemo(() => (displayResults ? resultsSignature(displayResults) : ""), [displayResults]);
  const resultsActionSessionId = displayResultsSessionId;
  const resultsPreviewSessionId = displayResultsSessionId || null;
  const resultArtifactsReady = Boolean(resultsPreviewSessionId && userFacingArtifacts.length);
  const activeResultsReportArtifact = useMemo(() => (displayResults ? pickPrimaryReportArtifact(displayResults.artifacts) : null), [displayResults]);
  const previewArtifact = useMemo(() => {
    const artifactInDisplay = (artifact?: Artifact | null) =>
      artifact && displayResults?.artifacts.some((candidate) => candidate.path === artifact.path)
        ? artifact
        : null;
    const selectedArtifactInDisplay =
      artifactInDisplay(selectedArtifact);
    const preferredReportInDisplay = artifactInDisplay(preferredReportArtifact);
    if (preferredReportInDisplay) return preferredReportInDisplay;
    if (resultsReportMode && activeResultsReportArtifact) return activeResultsReportArtifact;
    if (selectedArtifactInDisplay) return selectedArtifactInDisplay;
    if (!filePreview) return null;
    return (displayResults?.artifacts || []).find((artifact) => artifact.path === filePreview.path) || null;
  }, [activeResultsReportArtifact, displayResults, filePreview, preferredReportArtifact, resultsReportMode, selectedArtifact]);
  const activeFilePreview = useMemo(
    () => (previewArtifact && filePreview?.path === previewArtifact.path ? filePreview : null),
    [filePreview, previewArtifact]
  );
  const dropletReviewArtifact = useMemo(() => {
    if (!resultsPreviewSessionId || !activeConversationId || displayResults?.conversation_id !== activeConversationId) return null;
    const candidates = displayResults.artifacts.filter(artifact => artifact.name === "classification.json" && /^artifact:[a-f0-9]{16}$/.test(artifact.id || ""));
    const parent = (path: string) => path.replace(/[^/]+$/, "");
    const selected = previewArtifact ? candidates.filter(artifact => parent(artifact.path) === parent(previewArtifact.path)) : [];
    return selected.length === 1 ? selected[0] : candidates.length === 1 ? candidates[0] : null;
  }, [activeConversationId, displayResults, previewArtifact, resultsPreviewSessionId]);
  useEffect(() => {
    setDropletReview(current => current && (interactionLocked || current.conversationId !== activeConversationId || current.sessionId !== resultsPreviewSessionId) ? null : current);
  }, [activeConversationId, interactionLocked, resultsPreviewSessionId]);
  const tablePreview = useMemo(() => buildTablePreview(previewArtifact, activeFilePreview), [previewArtifact, activeFilePreview]);
  const showInlineFigures = Boolean(isReportTextArtifact(previewArtifact) && !activeFilePreview?.content.includes("## Result figures") && resultArtifactsReady && resultsPreviewSessionId && visualArtifacts.length > 0);
  const selectedSkill = useMemo(() => {
    const sorted = sortSkillItems(skillLibrary?.skills || []);
    return sorted.find((skill) => `${skill.source}:${skill.skill_id}` === selectedSkillKey) || null;
  }, [skillLibrary, selectedSkillKey]);
  const slashQuery = promptDraft.trimStart();
  const slashMenuCommands = useMemo(() => {
    if (!slashQuery.startsWith("/") || slashQuery.includes(" ")) return [];
    return SLASH_COMMANDS.filter((item) => item.command.startsWith(slashQuery.toLowerCase())).slice(0, 6);
  }, [slashQuery]);
  const slashMenuOpen = !isAnyBusy && slashMenuCommands.length > 0;
  const operationLabel = interactionLocked ? "" : operationStatusLabel(busy, "");
  const runStatusLabel = runCancelRequested
    ? jobStatus === "force_stopping"
      ? "Cancelling analysis"
      : runForceStopAvailable
      ? "Stop is waiting at a checkpoint"
      : "Stopping analysis"
    : operationStatusLabel(null, jobStatus) || "Running analysis";
  const visibleRunStatusLabel = runCancelRequested ? runStatusLabel : jobHeartbeatMessage || runStatusLabel;
  const unscopedConversations = conversations.filter((conversation) => !conversation.workspaceId);
  const compactAgentLayout = viewportWidth <= 820;
  const effectiveLeftCollapsed = leftCollapsed && !compactAgentLayout;
  const effectiveLeftWidth = effectiveLeftCollapsed ? 58 : leftWidth;
  const skillPreviewWidth = skillPreviewOpen ? Math.min(320, viewportWidth * 0.24) : 0;
  const availableWithPreview = Math.max(0, viewportWidth - 62 - effectiveLeftWidth - skillPreviewWidth);
  const baseRightWidth = fittedRightPanelWidth(viewportWidth, effectiveLeftWidth, rightWidth);
  const effectiveRightWidth = skillPreviewOpen
    ? baseRightWidth * availableWithPreview / Math.max(1, availableWithPreview + skillPreviewWidth)
    : baseRightWidth;
  const expandedCenterWidth = Math.max(360, viewportWidth - 56 - leftWidth - effectiveRightWidth);
  const rightCollapsedFr = Math.max(0.32, Math.min(1.1, effectiveRightWidth / expandedCenterWidth));
  const shellStyle = {
    "--left": `${effectiveLeftWidth}px`,
    "--right": `${effectiveRightWidth}px`,
    "--right-fr": `${rightCollapsedFr}fr`,
    "--skill-preview": `${skillPreviewWidth}px`,
  } as CSSProperties;

  const rememberWorkspace = (path?: string | null, options?: { activate?: boolean }) => {
    const cleanPath = String(path || "").trim();
    if (!cleanPath) return;
    const id = cleanPath;
    setWorkspaces((prev) => {
      if (prev.some((item) => item.id === id)) return prev;
      return [...prev, { id, path: cleanPath, name: workspaceName(cleanPath) }];
    });
    if (options?.activate !== false) setActiveWorkspaceId(id);
  };

  const rememberSourceWorkspaces = (sources?: DatasetSource[]) => {
    (sources || []).forEach((source) => rememberWorkspace(source.path, { activate: false }));
  };

  const forgetWorkspacePaths = (paths: Array<string | null | undefined>) => {
    const ids = new Set(paths.map((path) => normalizedPath(path)).filter(Boolean));
    if (ids.size === 0) return;

    setWorkspaces((prev) =>
      prev.filter((workspace) => !ids.has(normalizedPath(workspace.id)) && !ids.has(normalizedPath(workspace.path)))
    );
    setActiveWorkspaceId((current) => (current && ids.has(normalizedPath(current)) ? null : current));
    if (restoredWorkspaceSessionRef.current && ids.has(normalizedPath(restoredWorkspaceSessionRef.current))) {
      restoredWorkspaceSessionRef.current = null;
    }
  };

  const trashConversationRecords = (items: Conversation[]) => {
    if (items.length === 0) return;
    const deletedAt = new Date().toISOString();
    items.forEach((item) => {
      deletedConversationIdsRef.current.add(item.id);
      savePendingTurn(item.id, null);
    });
    setTrashedConversations((prev) => [
      ...items.map((item) => ({ ...item, deletedAt })),
      ...prev.filter(item => !items.some(next => next.id === item.id)),
    ]);
  };

  const removePersistedConversationState = (
    conversationIds: string[],
    workspacePaths: Array<string | null | undefined> = []
  ) => {
    if (typeof window === "undefined" || conversationIds.length === 0) return;
    try {
      const raw = window.localStorage.getItem(UI_STATE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw) as {
        conversations?: Conversation[];
        trashedConversations?: TrashedConversation[];
        workspaces?: Workspace[];
        activeConversationId?: string | null;
        activeWorkspaceId?: string | null;
        scanResult?: ScanPayload | null;
        results?: ResultsPayload | null;
        resultsSessionId?: string | null;
        resultsHistory?: ResultsSnapshot[];
        activeResultsSnapshotId?: string | null;
        manualResultsSnapshotId?: string | null;
        selectedArtifact?: Artifact | null;
        dismissedArtifactPaths?: string[];
      } & Record<string, unknown>;
      const idsToDrop = new Set(conversationIds);
      const workspacesToDrop = new Set(workspacePaths.map((path) => normalizedPath(path)).filter(Boolean));
      const remainingConversations = (Array.isArray(parsed.conversations) ? parsed.conversations : [])
        .filter((conversation) => conversation && !idsToDrop.has(conversation.id));
      const remainingWorkspaceIds = new Set(
        remainingConversations.map((conversation) => normalizedPath(conversation.workspaceId)).filter(Boolean)
      );
      const remainingWorkspaces = (Array.isArray(parsed.workspaces) ? parsed.workspaces : [])
        .filter((workspace) => {
          const workspaceId = normalizedPath(workspace.id);
          const workspacePath = normalizedPath(workspace.path);
          if (workspacesToDrop.has(workspaceId) || workspacesToDrop.has(workspacePath)) return false;
          return remainingWorkspaceIds.has(workspaceId) || remainingWorkspaceIds.has(workspacePath);
        });
      const activeConversationWasDropped = parsed.activeConversationId
        ? idsToDrop.has(parsed.activeConversationId)
        : false;
      const nextActiveConversationId = activeConversationWasDropped
        ? remainingConversations[0]?.id || null
        : parsed.activeConversationId || null;
      const nextActiveConversation = remainingConversations.find((conversation) => conversation.id === nextActiveConversationId);
      const nextActiveWorkspaceId = nextActiveConversation?.workspaceId || null;

      window.localStorage.setItem(UI_STATE_KEY, JSON.stringify({
        ...parsed,
        conversations: remainingConversations,
        trashedConversations: parsed.trashedConversations || [],
        workspaces: remainingWorkspaces,
        activeConversationId: nextActiveConversationId,
        activeWorkspaceId: nextActiveWorkspaceId,
        scanResult: null,
        results: null,
        resultsSessionId: null,
        resultsHistory: [],
        activeResultsSnapshotId: null,
        manualResultsSnapshotId: null,
        selectedArtifact: null,
        dismissedArtifactPaths: [],
      }));
    } catch {
      window.localStorage.removeItem(UI_STATE_KEY);
    }
  };

  const applyActiveConversationAfterRemoval = (remaining: Conversation[]) => {
    requestConversationBottom();
    const next = remaining[0] || null;
    setActiveConversationId(next?.id || null);
    conversationIdentityRef.current = next?.id || null;
    setMessages(next?.messages || []);
    setEvents([]);
    setJobId(null);
    setJobStatus("");
    setAssistantPending(false);
    setError(null);
    if (next?.workspaceId) {
      setActiveWorkspaceId(next.workspaceId);
      restoredWorkspaceSessionRef.current = null;
      setSession(null);
      setSourceError(null);
      restoreConversationRunState(next);
    } else {
      setActiveWorkspaceId(null);
      detachActiveWorkspaceSession();
      if (next) void createSession();
    }
  };

  const workspacePathsForSource = (source: DisplayDatasetSource | DatasetSource | null | undefined): string[] => {
    if (!source) return [];
    const children = "children" in source && Array.isArray(source.children) ? source.children : [];
    return [
      source.path,
      source.detected_from || "",
      ...children.flatMap((child) => [child.path, child.detected_from || ""]),
    ].filter((path) => Boolean(normalizedPath(path)));
  };

  const workspacePathsForSession = () => [
    activeWorkspaceId,
    session?.active_path,
    ...dataSources.flatMap((source) => [source.path, source.detected_from || ""]),
    ...displayDataSources.flatMap((source) => workspacePathsForSource(source)),
  ];

  const startResize = (side: "left" | "right", event: PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    if (side === "left" && leftCollapsed) return;
    const startX = event.clientX;
    const startLeft = leftWidth;
    const startRight = baseRightWidth;

    const onMove = (moveEvent: globalThis.PointerEvent) => {
      if (side === "left") {
        setLeftWidth(Math.max(220, Math.min(380, startLeft + moveEvent.clientX - startX)));
      } else {
        setRightWidth(Math.max(360, Math.min(820, startRight - (moveEvent.clientX - startX))));
      }
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const runAction = async <T,>(label: string, action: () => Promise<T>, propagateError = false): Promise<T | undefined> => {
    setBusy(label);
    setError(null);
    try {
      return await action();
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") return undefined;
      const message = prettyError(e);
      setError(message);
      if (propagateError) throw new Error(message);
      return undefined;
    } finally {
      setBusy(null);
    }
  };

  const clearRunState = () => {
    selectedArtifactPathRef.current = null;
    filePreviewRequestRef.current += 1;
    setDismissedArtifactPaths([]);
    setFilePreviewLoadingPath(null);
    setFilePreviewError(null);
    setScanResult(null);
    setPlanSnapshot(null);
    setJobId(null);
    setJobStatus("");
    setJobHeartbeatMessage("");
    setEvents([]);
    setResults(null);
    setResultsSessionId(null);
    setActiveResultsSnapshotId(null);
    setManualResultsSnapshotId(null);
    setSelectedArtifact(null);
    setPreferredReportArtifact(null);
    setResultsReportMode(false);
    setFilePreview(null);
    setResultsHistory([]);
    setPendingResultsDeleteId(null);
  };

  const detachActiveWorkspaceSession = () => {
    restoredWorkspaceSessionRef.current = null;
    setSession(null);
    clearRunState();
    setSourceError(null);
  };

  const captureCurrentRunState = (): ConversationRunState => ({
    sourcePaths: isRestoringWorkspace
      ? conversations.find(item => item.id === activeConversationId)?.runState?.sourcePaths || dataSources.map(source => source.path)
      : dataSources.map(source => source.path),
    scanResult,
    planSnapshot,
    results,
    resultsSessionId,
    resultsHistory,
    activeResultsSnapshotId,
    manualResultsSnapshotId,
    selectedArtifact,
    dismissedArtifactPaths,
    rightPanelMode,
    resultsOpen,
  });

  const restoreConversationRunState = (conversation: Conversation | null) => {
    const state = conversation?.workspaceId ? conversation.runState : null;
    if (!state) {
      clearRunState();
      return;
    }
    selectedArtifactPathRef.current = state.selectedArtifact?.path || null;
    filePreviewRequestRef.current += 1;
    setFilePreviewLoadingPath(null);
    setFilePreviewError(null);
    setScanResult(sanitizeScanPayload(state.scanResult || null));
    setPlanSnapshot(state.planSnapshot || null);
    setResults(state.results ? sanitizeResultsPayload(state.results) : null);
    // Task switches create a fresh server session. Snapshot IDs may refer to a
    // stopped service, so wait for the new session before loading any previews.
    setResultsSessionId(null);
    setResultsHistory((state.resultsHistory || [])
      .map((snapshot) => sanitizeResultsSnapshot(snapshot))
      .map((snapshot): ResultsSnapshot | null => snapshot ? { ...snapshot, sessionId: null } : null)
      .filter((snapshot): snapshot is ResultsSnapshot => Boolean(snapshot)));
    setActiveResultsSnapshotId(state.activeResultsSnapshotId || null);
    setManualResultsSnapshotId(state.manualResultsSnapshotId || null);
    setDismissedArtifactPaths(state.dismissedArtifactPaths || []);
    setSelectedArtifact(state.selectedArtifact || null);
    setPreferredReportArtifact(null);
    setResultsReportMode(false);
    setFilePreview(null);
    setRightPanelMode(state.rightPanelMode || "plan");
    setResultsOpen(Boolean(state.resultsOpen));
  };

  const persistRunStateForConversation = (conversationId: string | null) => {
    if (!conversationId) return;
    if (deletedConversationIdsRef.current.has(conversationId)) return;
    const nextRunState = captureCurrentRunState();
    setConversations((prev) =>
      prev.map((conversation) =>
        conversation.id === conversationId ? { ...conversation, runState: nextRunState } : conversation
      )
    );
  };

  const scrollConversationElementToBottom = () => {
    const scroller = document.querySelector<HTMLDivElement>(".conversation-scroll") || conversationScrollRef.current;
    if (scroller) {
      programmaticScrollUntilRef.current = Date.now() + 160;
      const target = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
      scroller.scrollTo({ top: target, behavior: "auto" });
      scroller.scrollTop = target;
      conversationEndRef.current?.scrollIntoView({ block: "end", inline: "nearest", behavior: "auto" });
      scroller.scrollTop = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
      return;
    }
    conversationEndRef.current?.scrollIntoView({ block: "end", behavior: "auto" });
  };

  const scheduleConversationBottomSettle = () => {
    const maybeScroll = () => {
      if (forceScrollToBottomRef.current || shouldStickToBottomRef.current) {
        scrollConversationElementToBottom();
      }
    };
    window.requestAnimationFrame(maybeScroll);
    window.setTimeout(maybeScroll, 80);
    window.setTimeout(maybeScroll, 240);
    window.setTimeout(maybeScroll, 700);
  };

  const requestConversationBottom = () => {
    shouldStickToBottomRef.current = true;
    forceScrollToBottomRef.current = true;
    setShowJumpToBottom(false);
    scheduleConversationBottomSettle();
  };

  const createConversation = (title = "New chat", workspaceId = activeWorkspaceId, id = newConversationId()) => {
    const liveActiveConversationId =
      activeConversationId &&
      !deletedConversationIdsRef.current.has(activeConversationId) &&
      conversations.some((conversation) => conversation.id === activeConversationId)
        ? activeConversationId
        : null;
    persistRunStateForConversation(liveActiveConversationId);
    conversationIdentityRef.current = id;
    if (workspaceId) rememberWorkspace(workspaceId);
    const conversation: Conversation = { id, title, messages: [], workspaceId, runState: null };
    requestConversationBottom();
    setConversations((prev) => [conversation, ...prev]);
    setActiveConversationId(id);
    setMessages([]);
    setEvents([]);
    setJobId(null);
    setJobStatus("");
    setAssistantPending(false);
    setError(null);
    return id;
  };

  const setActiveConversation = (conversation: Conversation) => {
    markRead(conversation.id);
    conversationIdentityRef.current = conversation.id;
    if (conversation.id !== activeConversationId) persistRunStateForConversation(activeConversationId);
    requestConversationBottom();
    setActiveConversationId(conversation.id);
    setMessages(conversation.messages);
    setEvents([]);
    setJobId(null);
    setJobStatus("");
    const turn = runningTurnsRef.current.get(conversation.id);
    messageAbortRef.current = turn?.controller || null;
    agentJobRef.current = turn?.jobId || null;
    setAssistantPending(Boolean(turn));
    setAgentCanSteer(turn?.ready || false);
    setAgentProgress(turn?.progress || "");
    setError(null);
    if (conversation.workspaceId) {
      setActiveWorkspaceId(conversation.workspaceId);
      restoredWorkspaceSessionRef.current = null;
      setSession(null);
      setSourceError(null);
      restoreConversationRunState(conversation);
    } else {
      setActiveWorkspaceId(null);
      detachActiveWorkspaceSession();
      void createSession();
    }
  };

  const deleteConversation = async (conversationId: string) => {
    const deleted = conversations.find((item) => item.id === conversationId);
    if (!deleted) return;
    const snapshot = conversationId === activeConversationId && session?.active_path
      ? { ...deleted, runState: captureCurrentRunState() } : deleted;
    const confirmed = await runAction("trash-conversation", async () => {
      const response = await api(`/api/agent/threads/${encodeURIComponent(conversationId)}`, {
        method: "DELETE", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ snapshot }),
      });
      if (!response.ok) throw new Error(await response.text());
      return true;
    });
    if (!confirmed) return;
    const remaining = conversations.filter((item) => item.id !== conversationId);
    const deletingActiveConversation = conversationId === activeConversationId;
    trashConversationRecords([snapshot]);
    setConversations(remaining);
    const deletedWorkspacePaths = [
      deleted?.workspaceId,
      ...(deletingActiveConversation ? workspacePathsForSession() : []),
    ].filter(path => !remaining.some(item => normalizedPath(item.workspaceId) === normalizedPath(path)));
    removePersistedConversationState([conversationId], deletedWorkspacePaths);
    const remainingUsesDeletedWorkspace = Boolean(
      deleted?.workspaceId &&
      remaining.some((item) => normalizedPath(item.workspaceId) === normalizedPath(deleted.workspaceId))
    );
    if (
      deleted?.workspaceId &&
      !remainingUsesDeletedWorkspace
    ) {
      forgetWorkspacePaths(deletedWorkspacePaths);
    }
    if (deletingActiveConversation) {
      clearRunState();
    }
    if (!deletingActiveConversation) return;

    applyActiveConversationAfterRemoval(remaining);
  };

  const updateConversationMessages = (conversationId: string | null, nextMessages: ChatMessage[]) => {
    if (!conversationId) return;
    setConversations((prev) =>
      prev.map((conversation) => {
        if (conversation.id !== conversationId) return conversation;
        const firstUserMessage = nextMessages.find((message) => message.role === "user")?.body.trim();
        return {
          ...conversation,
          title:
            conversation.title === "New chat" && firstUserMessage
              ? firstUserMessage.slice(0, 42)
              : conversation.title,
          messages: nextMessages,
        };
      })
    );
  };

  const openTrash = async () => {
    const payload = await runAction("load-trash", async () => {
      const response = await api("/api/conversations/trash");
      if (!response.ok) throw new Error(await response.text());
      return await response.json() as { conversations: Array<{ id: string; deleted_at: string; purge_started?: boolean; snapshot?: Conversation; sources: Array<{ path: string }> }> };
    });
    if (!payload) return;
    setTrashedConversations(payload.conversations.map(record => ({
      ...(record.snapshot || { id: record.id, title: "Archived conversation", messages: [], workspaceId: record.sources[0]?.path || null, runState: null }),
      deletedAt: record.deleted_at,
      purgeStarted: Boolean(record.purge_started),
    })));
    setTrashOpen(true);
  };

  const toggleTrashDrawer = () => {
    if (trashOpen) {
      setTrashOpen(false);
      return;
    }
    if (effectiveLeftCollapsed) setLeftCollapsed(false);
    void openTrash();
  };

  const restoreTrashedConversation = async (conversation: TrashedConversation) => {
    const restored = await runAction("restore-conversation", async () => {
      const response = await api(`/api/conversations/${encodeURIComponent(conversation.id)}/restore`, { method: "POST" });
      if (!response.ok) throw new Error(await response.text());
      return true;
    });
    if (!restored) return;
    deletedConversationIdsRef.current.delete(conversation.id);
    setTrashedConversations(current => current.filter(item => item.id !== conversation.id));
    setConversations(current => [conversation, ...current.filter(item => item.id !== conversation.id)]);
    if (conversation.workspaceId) rememberWorkspace(conversation.workspaceId);
    setActiveConversation(conversation);
    setTrashOpen(false);
  };

  const purgeTrashedConversation = async (conversation: TrashedConversation) => {
    if (!window.confirm(t('Permanently delete "{0}" and its analysis outputs, plans and cached history? Original source data will be kept.', { 0: conversation.title }))) return;
    const purged = await runAction("purge-conversation", async () => {
      const response = await api(`/api/conversations/${encodeURIComponent(conversation.id)}/purge`, { method: "DELETE" });
      if (!response.ok) throw new Error(await response.text());
      return true;
    });
    if (purged) setTrashedConversations(current => current.filter(item => item.id !== conversation.id));
    else {
      // Preserve the deletion error while updating whether Restore is still safe.
      try {
        const response = await api("/api/conversations/trash");
        if (response.ok) {
          const payload = await response.json() as { conversations: Array<{ id: string; purge_started?: boolean }> };
          setTrashedConversations(current => current.map(item => ({ ...item,
            purgeStarted: Boolean(payload.conversations.find(record => record.id === item.id)?.purge_started),
          })));
        }
      } catch { /* The original deletion failure remains visible. */ }
    }
  };

  const appendAgentMessage = (title: string, body: string, conversationId = activeConversationId) => {
    const message: ChatMessage = { role: "agent", title, body };
    requestConversationBottom();
    setMessages((prev) => {
      const next = [...prev, message];
      updateConversationMessages(conversationId, next);
      return next;
    });
  };

  const patchSession = async (body: Record<string, unknown>, targetSessionId = sessionId) => {
    if (!targetSessionId) return undefined;
    const r = await api(`/api/session/${targetSessionId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(await r.text());
    return (await r.json()) as SessionInfo;
  };

  const syncServerHistory = async (
    nextMessages: ChatMessage[],
    targetSessionId: string,
    options?: { excludeTrailingUser?: boolean }
  ) => {
    const historyMessages =
      options?.excludeTrailingUser && nextMessages[nextMessages.length - 1]?.role === "user"
        ? nextMessages.slice(0, -1)
        : nextMessages;
    const chatHistory = historyMessages.map((message) => ({
      role: message.role === "agent" ? "assistant" : "user",
      content: message.body,
      image_paths: message.images?.map(i=>i.path) || [],
      attachment_ids: message.files?.map(file=>file.attachment_id).filter(Boolean) || [],
    }));
    await patchSession({ chat_history: chatHistory }, targetSessionId);
  };

  const refreshRetainedTurnOutputs = async (
    targetSessionId: string,
    conversationId: string,
    isCurrentTurn: () => boolean
  ) => {
    const resultsVersion = resultsApplyVersionRef.current;
    const refreshController = new AbortController();
    const timeout = window.setTimeout(() => refreshController.abort(), 8000);
    const readSnapshot = async <T,>(path: string): Promise<T> => {
      const response = await api(path, { signal: refreshController.signal });
      if (!response.ok) throw new Error("Could not refresh retained outputs.");
      return await response.json() as T;
    };
    try {
      // A model response can fail after its scientific tools have saved outputs.
      // Read their current state without rerunning tools or replacing the error.
      const [latestSession, latestResults] = await Promise.allSettled([
        readSnapshot<SessionInfo>(`/api/session/${targetSessionId}`),
        readSnapshot<ResultsPayload>(`/api/session/${targetSessionId}/results`),
      ]);
      if (!isCurrentTurn() || deletedConversationIdsRef.current.has(conversationId)) return;
      if (latestSession.status === "fulfilled" && latestSession.value.conversation_id === conversationId && latestSession.value.session_id === targetSessionId) {
        setSession(latestSession.value);
      }
      if (latestResults.status !== "fulfilled" || latestResults.value.conversation_id !== conversationId || resultsApplyVersionRef.current !== resultsVersion) return;
      const retained = sanitizeResultsPayload(latestResults.value);
      if (!retained.artifacts.length || (results && resultsSignature(results) === resultsSignature(retained))) return;
      if (manualResultsSnapshotSelectionRef.current) {
        const snapshot = createResultsSnapshot(retained, targetSessionId);
        setResultsHistory(previous => [snapshot, ...previous.filter(item => item.id !== snapshot.id && item.signature !== snapshot.signature)].slice(0, 30));
      } else {
        applyResultsPayload(retained, targetSessionId, { preserveCurrentSelection: true });
      }
    } catch {
      // Recovery is best effort; the original turn failure remains visible.
    } finally {
      window.clearTimeout(timeout);
    }
  };

  const sendMessage = async (
    prompt: string,
    baseMessages: ChatMessage[],
    conversationId: string,
    options?: { targetSessionId?: string; imagePaths?: string[]; attachmentIds?: string[]; resumeJobId?: string }
  ) => {
    requestConversationBottom();
    setStartingTurnIds(ids => [...new Set([...ids, conversationId])]);
    setAssistantPending(true);
    setAgentProgress("Connecting to Liquid Agent...");
    const controller = new AbortController();
    messageAbortRef.current = controller;
    const turn = {controller, progress: "Connecting to Liquid Agent...", jobId: null as string | null, ready: false};
    runningTurnsRef.current.set(conversationId, turn);
    const isVisibleTurn = () => conversationIdentityRef.current === conversationId;
    const appendBackgroundReply = (reply: ChatMessage, payload?: MessagePayload) => {
      setConversations(current => current.map(item => item.id === conversationId ? {
        ...item, messages: [...item.messages, reply],
        workspaceId: payload?.dataset_path || payload?.session?.active_path || item.workspaceId,
        runState: payload?.plan ? {...item.runState,
          sourcePaths: payload.session?.data_sources?.map(source => source.path) || item.runState?.sourcePaths,
          planSnapshot: createPlanSnapshot(payload.plan, payload.plan_lines || []),
        } : item.runState,
      } : item));
    };
    const startedAt = performance.now();
    let effectiveSessionId = options?.targetSessionId || sessionId;
    let turnStarted = false;
    try {
      const created = sessionId || options?.targetSessionId ? undefined : await createSession({ conversationId });
      effectiveSessionId = effectiveSessionId || created?.session_id;
      if (!effectiveSessionId) return;
      const liveSession = await api(`/api/session/${effectiveSessionId}`);
      if (liveSession.status === 404 && options?.resumeJobId) {
        savePendingTurn(conversationId,null);
        throw new Error("The local service restarted before this turn could reconnect. Completed files are retained. Ask to continue the unfinished work; nothing was automatically rerun.");
      }
      if (liveSession.status === 404) {
        // Server sessions are ephemeral; the conversation identity is not.
        const restored = await createSession({ preserveRunState: true, conversationId });
        if (!restored) throw new Error("Could not reconnect this conversation.");
        effectiveSessionId = restored.session_id;
        const paths = session?.data_sources?.map(source => source.path) || [];
        if (!paths.length && session?.active_path) paths.push(session.active_path);
        for (const path of paths) {
          const attached = await api(`/api/session/${effectiveSessionId}/sources`, {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path }),
          });
          if (!attached.ok) throw new Error(await attached.text());
        }
        const restoredState = await patchSession({
          assistant_goal: session?.assistant_goal || "",
          metadata_ignored: session?.metadata_ignored || false,
          metadata_override: session?.metadata_override || {},
          llm_model: session?.llm_model_selection || "auto",
        }, effectiveSessionId);
        if (!restoredState) throw new Error("Could not restore this conversation's settings.");
        if (isVisibleTurn()) setSession(restoredState);
      } else if (!liveSession.ok) throw new Error(await liveSession.text());
      if (!options?.resumeJobId) await syncServerHistory(baseMessages, effectiveSessionId, { excludeTrailingUser: true });
      else { const restored = await liveSession.json(); if (isVisibleTurn()) setSession(restored); }

      const payload = await runAgentTurn<MessagePayload>({
          sessionId: effectiveSessionId,
          conversationId,
          message: prompt,
          imagePaths: options?.imagePaths,
          attachmentIds: options?.attachmentIds,
          resumeJobId: options?.resumeJobId,
          onTerminal: () => savePendingTurn(conversationId,null),
          signal: controller.signal,
          onProgress: text => { turn.progress = text; if (isVisibleTurn()) setAgentProgress(text); },
          onJob: id => { if (id) { turnStarted = true; watchTask(conversationId, id); } turn.jobId = id; if (isVisibleTurn()) agentJobRef.current = id; if(id)savePendingTurn(conversationId,{jobId:id,sessionId:effectiveSessionId!,message:prompt}); },
          onReady: ready => { turn.ready = ready; if (isVisibleTurn()) setAgentCanSteer(ready); },
      });
      if (!payload || deletedConversationIdsRef.current.has(conversationId)) return;
      if (controller.signal.aborted) return;
      const reply: ChatMessage = {
        role: "agent",
        title: payload.route === "plan" ? "Plan updated" : "Liquid Agent",
        body: payload.reply || "I am ready. Choose a dataset folder from New chat, or tell me the dataset path here.",
        responseMs: performance.now() - startedAt,
      };
      if (!isVisibleTurn()) {
        appendBackgroundReply(reply, payload);
        if (payload.route === "run") {
          const mode = payload.execution_mode || payload.action?.execution_mode || "single";
          const task = payload.task_key || payload.action?.task_selector;
          if (mode === "single" && !task) throw new Error("No runnable step was returned for this task.");
          const endpoint = mode === "autopilot" ? "autopilot" : `tasks/${encodeURIComponent(String(task))}/job`;
          const response = await api(`/api/session/${effectiveSessionId}/${endpoint}?thread_id=${encodeURIComponent(conversationId)}`, {method: "POST"});
          if (!response.ok) throw new Error(await response.text());
        }
        return;
      }
      if (payload.session) setSession(payload.session);
      const workspacePath = payload.dataset_path || payload.session?.active_path;
      rememberWorkspace(workspacePath);
      rememberSourceWorkspaces(payload.session?.data_sources);
      if (workspacePath) {
        setConversations((prev) =>
          prev.map((conversation) =>
            conversation.id === conversationId ? { ...conversation, workspaceId: workspacePath } : conversation
          )
        );
      }
      if (payload.route === "plan" || payload.plan_changed || (!["codex", "gemini"].includes(String(payload.runtime)) && payload.plan)) {
        const sanitizedPayload = sanitizeScanPayload(payload) || payload;
        setScanResult(sanitizedPayload);
        setPlanSnapshot(createPlanSnapshot(sanitizedPayload.plan || null, sanitizedPayload.plan_lines || []));
        setRightPanelMode("plan");
      }
      requestConversationBottom();
      setMessages((current) => {
        const currentStillContainsBase =
          current.length >= baseMessages.length &&
          baseMessages.every((message, index) => {
            const currentMessage = current[index];
            return (
              currentMessage?.role === message.role &&
              currentMessage?.title === message.title &&
              currentMessage?.body === message.body
            );
          });
        const nextMessages = currentStillContainsBase ? [...current, reply] : [...baseMessages, reply];
        updateConversationMessages(conversationId, nextMessages);
        return nextMessages;
      });
      if (payload.route === "results") {
        await loadResults(effectiveSessionId);
      } else if (payload.route === "metadata") {
        setSourcesOpen(true);
      } else if (payload.route === "skills") {
        setSkillsOpen(true);
      } else if (payload.route === "stop") {
        await cancelCurrentRun();
      } else if (payload.route === "run") {
        setRightPanelMode("plan");
        const executionMode = payload.execution_mode || payload.action?.execution_mode || "single";
        const taskSelector = payload.task_key || payload.action?.task_selector || null;
        await startAutopilot(
          effectiveSessionId,
          executionMode === "autopilot" ? null : taskSelector,
          conversationId,
          executionMode
        );
      }
    } catch (exc) {
      if (exc instanceof DOMException && exc.name === "AbortError") {
        savePendingTurn(conversationId,null);
        if (!deletedConversationIdsRef.current.has(conversationId)) {
          const stopped: ChatMessage = { role: "agent", title: "Stop requested", body: "The response was stopped and cancellation was requested. Completed outputs are retained. You can ask to continue the unfinished work." };
          if (!isVisibleTurn()) { appendBackgroundReply(stopped); return; }
          setMessages(current => {
            const next = [...current, stopped];
            updateConversationMessages(conversationId, next);
            return next;
          });
        }
      }
      if (!(exc instanceof DOMException && exc.name === "AbortError")) {
        const detail = prettyError(exc);
        if (isVisibleTurn()) setError(detail);
        if (!deletedConversationIdsRef.current.has(conversationId)) {
          const failure: ChatMessage = { role: "agent", title: "Turn failed", body: `This turn did not complete. ${detail}\n\nNo substitute model or fallback answer was used. You can retry this message.` };
          if (!isVisibleTurn()) { appendBackgroundReply(failure); return; }
          setMessages(current => {
            const next = [...current, failure];
            updateConversationMessages(conversationId, next);
            return next;
          });
          if (turnStarted && effectiveSessionId) {
            await refreshRetainedTurnOutputs(effectiveSessionId, conversationId, () =>
              isVisibleTurn() && runningTurnsRef.current.get(conversationId) === turn
            );
          }
        }
      }
    } finally {
      setStartingTurnIds(ids => ids.filter(id => id !== conversationId));
      runningTurnsRef.current.delete(conversationId);
      if (messageAbortRef.current === controller) messageAbortRef.current = null;
      if (isVisibleTurn()) { setAssistantPending(false); setAgentProgress(""); }
    }
  };

  const reconnectingTurnRef=useRef<string|null>(null);
  useEffect(()=>{
    if(!activeConversationId || messageAbortRef.current)return;
    const pending=readPendingTurn(activeConversationId);
    if(!pending || reconnectingTurnRef.current===pending.jobId)return;
    reconnectingTurnRef.current=pending.jobId;
    void sendMessage(pending.message,messages,activeConversationId,{targetSessionId:pending.sessionId,resumeJobId:pending.jobId});
  },[activeConversationId]);

  const createSession = async (options?: { preserveRunState?: boolean; conversationId?: string }) => {
    const identity = options?.conversationId || conversationIdentityRef.current || activeConversationId || null;
    if (sessionCreationRef.current?.id === identity) return sessionCreationRef.current.promise;
    const pending = runAction("create-session", async () => {
      const r = await api("/api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conversation_id: identity || undefined }),
      });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as SessionInfo;
    });
    sessionCreationRef.current = { id: identity, promise: pending };
    try {
      const created = await pending;
      if (created && conversationIdentityRef.current === identity) {
        setSession(created);
        if (!options?.preserveRunState) clearRunState();
        rememberWorkspace(created.active_path);
      }
      return created;
    } finally {
      if (sessionCreationRef.current?.promise === pending) sessionCreationRef.current = null;
    }
  };

  const loadSkillLibrary = async () => {
    const r = await api("/api/skills");
    if (!r.ok) return undefined;
    const payload = (await r.json()) as SkillLibraryPayload;
    setSkillLibrary(payload);
    return payload;
  };

  const selectProfessionalSkill = async (key: string, reference?: string) => {
    const version = ++skillLoadVersion.current;
    if (!skillPreviewOpen) skillTriggerRef.current = document.activeElement as HTMLElement;
    setSkillPreviewOpen(true);
    setSkillPreviewError("");
    setSelectedSkillKey(key);
    setLoadedSkill(null);
    try {
      const response = await api(`/api/skills/${encodeURIComponent(key)}/load${reference ? `?reference=${encodeURIComponent(reference)}` : ""}`);
      if (!response.ok) throw new Error(await response.text());
      const payload = await response.json() as { content?: string; skills?: Array<{ key: string; instructions: string; references: string[] }> };
      if (version !== skillLoadVersion.current) return;
      const selected = payload.skills?.find(item => item.key === key);
      setLoadedSkill({ key, reference, body: payload.content || selected?.instructions || "No guidance available.", references: selected?.references || (loadedSkill?.key === key ? loadedSkill.references : []) });
    } catch (cause) {
      if (version === skillLoadVersion.current) setSkillPreviewError(String(cause));
    }
  };

  const ensureSessionForSkillAction = async () => {
    if (sessionId) return sessionId;
    const created = await createSession({ preserveRunState: true });
    return created?.session_id;
  };

  const rememberSkillNote = async () => {
    const note = skillNoteDraft.trim();
    if (!note || busy) return;
    const loweredNote = note.toLowerCase();
    const noteLooksPersonal = /my preference|personal preference|user preference|我的偏好|个人偏好|用户偏好/.test(loweredNote);
    const memoryType = skillMemoryType === "personal" || noteLooksPersonal
      ? "personal"
      : "professional";
    const targetSessionId = await ensureSessionForSkillAction();
    if (!targetSessionId) return;
    const payload = await runAction("skill-remember", async () => {
      const r = await api(`/api/session/${targetSessionId}/skills/remember`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          note,
          domains: memoryType === "personal" ? ["personal preference", "liquid biopsy"] : ["professional practice", "liquid biopsy"],
          memory_type: memoryType,
        }),
      });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as { skill: SkillItem; library: SkillLibraryPayload };
    });
    if (!payload) return;
    setSkillLibrary(payload.library);
    setSkillNoteDraft("");
    setSkillStatus(`Saved to ${payload.skill.skill_id}.`);
    appendAgentMessage(
      "Skills",
      `Saved reusable ${memoryType === "personal" ? "personal preference" : "professional method note"} to \`${payload.skill.skill_id}\`. Future planning can retrieve this context when it matches the dataset or question.`
    );
  };

  const ingestSkillSourceFromDraft = async () => {
    const source = skillSourceDraft.trim();
    if (!source || busy) return;
    const targetSessionId = await ensureSessionForSkillAction();
    if (!targetSessionId) return;
    const payload = await runAction("skill-ingest", async () => {
      const r = await api(`/api/session/${targetSessionId}/skills/ingest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source,
          title: "Liquid-biopsy source notes",
          domains: ["liquid biopsy", "genomics", "cancer research"],
        }),
      });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as { skill: SkillItem; library: SkillLibraryPayload };
    });
    if (!payload) return;
    setSkillLibrary(payload.library);
    setSkillSourceDraft("");
    setSkillStatus(`Learned ${payload.skill.skill_id}.`);
    appendAgentMessage(
      "Skill learned",
      `Distilled \`${source}\` into \`${payload.skill.skill_id}\`. The skill library now has ${payload.library.count} skill documents.`
    );
  };


  const addSourcePath = async (
    path: string,
    targetSessionId = sessionId,
    options?: { preserveRunState?: boolean; announceScan?: boolean; conversationId?: string | null; newChat?: boolean; replace?: boolean }
  ) => {
    const cleanPath = path.trim();
    if (!cleanPath) return undefined;
    const initialIdentity = conversationIdentityRef.current;
    const existingId = options?.newChat ? null : options?.conversationId || initialIdentity;
    const conversationId = existingId || newConversationId();
    const reuseSession = existingId && !options?.replace && targetSessionId &&
      (options?.conversationId || session?.conversation_id === conversationId);
    setBusy("add-source");
    setSourceError(null);
    let payload: { sources: DatasetSource[]; session: SessionInfo };
    try {
      const url = reuseSession ? `/api/session/${targetSessionId}/sources` : "/api/session";
      const body = reuseSession ? { path: cleanPath } : { conversation_id: conversationId, initial_source_path: cleanPath };
      const response = await api(url, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error(await response.text());
      if (reuseSession) {
        payload = await response.json();
      } else {
        const created: SessionInfo & { initial_source_applied?: boolean } = await response.json();
        if (created.initial_source_applied) {
          payload = { session: created, sources: created.data_sources || [] };
        } else {
          // A still-running older service accepts session creation but ignores initial_source_path.
          const attached = await api(`/api/session/${created.session_id}/sources`, {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: cleanPath }),
          });
          if (!attached.ok) throw new Error(await attached.text());
          payload = await attached.json();
        }
      }
    } catch (exc) {
      setSourceError(prettyError(exc));
      return undefined;
    } finally {
      setBusy(null);
    }
    if (payload) {
      if (deletedConversationIdsRef.current.has(conversationId)) return undefined;
      const workspacePath = payload.session.active_path || cleanPath;
      const title = options?.newChat ? "New chat" : workspaceName(workspacePath);
      if (conversationIdentityRef.current !== (existingId || initialIdentity)) {
        if (options?.preserveRunState) return undefined;
        // Keep an accepted attachment with its owner even if the user switched tasks during discovery.
        const runState = { sourcePaths: payload.sources.map(source => source.path) };
        rememberWorkspace(workspacePath, { activate: false });
        setConversations(prev => existingId
          ? prev.map(item => item.id === conversationId ? { ...item, workspaceId: workspacePath, runState } : item)
          : [{ id: conversationId, title, messages: [], workspaceId: workspacePath, runState }, ...prev]);
        return payload;
      }
      if (!existingId) createConversation(title, workspacePath, conversationId);
      if (!options?.preserveRunState) clearRunState();
      setSession(payload.session);
      setSourcePathDraft("");
      rememberWorkspace(workspacePath);
      rememberSourceWorkspaces(payload.sources);
      if (existingId && !options?.preserveRunState) {
        setConversations(prev => prev.map(item => item.id === conversationId ? { ...item, workspaceId: workspacePath } : item));
      }
      setRightPanelMode("plan");
      const scanPayload = await scanDataset(payload.session.session_id, payload.session, { includePlan: false });
      if (conversationIdentityRef.current !== conversationId || deletedConversationIdsRef.current.has(conversationId)) return undefined;
      const shouldAnnounceScan = options?.announceScan ?? !options?.preserveRunState;
      if (conversationId && shouldAnnounceScan) {
        const message: ChatMessage = {
          role: "agent",
          title: "Source scanned",
          body: scanSummaryMessage(scanPayload, workspacePath, payload.sources.length),
        };
        requestConversationBottom();
        setMessages((prev) => {
          if (prev.some((item) => item.role === message.role && item.title === message.title && item.body === message.body)) {
            return prev;
          }
          const next = [...prev, message];
          updateConversationMessages(conversationId, next);
          return next;
        });
      }
      await loadResults(payload.session.session_id, { quietEmpty: true });
    }
    return payload;
  };

  const submitSourcePathDraft = () => {
    if (!sourcePathDraft.trim() || busy === "add-source" || busy === "scan") return;
    void addSourcePath(sourcePathDraft);
  };

  const removeSourcesByPaths = async (pathsToForget: Array<string | null | undefined>) => {
    const idsToForget = new Set(pathsToForget.map((path) => normalizedPath(path)).filter(Boolean));
    const removedConversations = conversations.filter(
      (conversation) => conversation.workspaceId && idsToForget.has(normalizedPath(conversation.workspaceId))
    );
    const snapshots = removedConversations.map(item => item.id === activeConversationId ? { ...item, runState: captureCurrentRunState() } : item);
    const payload = await runAction("remove-source", async () => {
      const r = await api("/api/conversations/trash", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_paths: pathsToForget.filter(Boolean), conversations: snapshots,
          snapshot_cache: conversations.map(item => item.id === activeConversationId ? { ...item, runState: captureCurrentRunState() } : item),
        }),
      });
      if (!r.ok) throw new Error(await r.text());
      return await r.json() as { conversations: Array<{ id: string }> };
    });
    if (payload) {
      const removedIds = new Set(payload.conversations.map(item => item.id));
      const removed = conversations.filter(item => removedIds.has(item.id));
      const remainingConversations = conversations.filter(item => !removedIds.has(item.id));
      clearRunState();
      setSession(null);
      if (removed.length) {
        trashConversationRecords(removed.map(item => snapshots.find(snapshot => snapshot.id === item.id) || item));
        setConversations(remainingConversations);
        removePersistedConversationState([...removedIds], pathsToForget);
        if (removedIds.has(activeConversationId || "")) {
          applyActiveConversationAfterRemoval(remainingConversations);
        }
      }
      forgetWorkspacePaths(pathsToForget);
      setActiveWorkspaceId(null);
    }
  };

  const removeSource = (source: DatasetSource) => removeSourcesByPaths(workspacePathsForSource(source));
  const clearSources = () => removeSourcesByPaths(workspacePathsForSession());

  const removeDisplaySource = async (source: DisplayDatasetSource) => {
    if (source.display_group) {
      await clearSources();
      return;
    }
    await removeSource(source);
  };

  const scanDataset = async (
    targetSessionId = sessionId,
    sessionHint = session,
    options?: { includePlan?: boolean }
  ) => {
    if (!targetSessionId) return undefined;
    const owner = sessionHint?.conversation_id || conversationIdentityRef.current;
    const includePlan = options?.includePlan !== false;
    const payload = await runAction("scan", async () => {
      const r = await api(`/api/session/${targetSessionId}/scan${includePlan ? "" : "?include_plan=0"}`, { method: "POST" });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as ScanPayload;
    });
    if (payload) {
      let latestSession = payload.session;
      try {
        const r = await api(`/api/session/${targetSessionId}`);
        if (r.ok) latestSession = (await r.json()) as SessionInfo;
      } catch {
        // The scan payload remains usable if the follow-up snapshot fails.
      }
      if (owner !== conversationIdentityRef.current) return payload;
      const sessionPayload = scanPayloadFromSessionInfo(latestSession);
      const nextScanResult: ScanPayload = {
        ...payload,
        profile: payload.profile || sessionPayload?.profile,
        plan: compactPlanPayload(payload.plan || sessionPayload?.plan),
        ledger: compactLedgerSummary(payload.ledger || sessionPayload?.ledger),
        plan_lines: payload.plan_lines || sessionPayload?.plan_lines || [],
        session: latestSession || payload.session,
      };
      setScanResult(nextScanResult);
      if (includePlan || nextScanResult.plan || nextScanResult.plan_lines?.length) {
        setPlanSnapshot(createPlanSnapshot(nextScanResult.plan || null, nextScanResult.plan_lines || []));
      }
      if (includePlan && (nextScanResult.plan || nextScanResult.plan_lines?.length)) {
        setRightPanelMode("plan");
      }
      if (latestSession) setSession(latestSession);
      rememberWorkspace(latestSession?.active_path || payload.session?.active_path || sessionHint?.active_path);
      rememberSourceWorkspaces(latestSession?.data_sources || payload.session?.data_sources);
      return nextScanResult;
    }
    return payload;
  };

  const refreshMetadataState = async (nextState: Pick<SessionInfo, "metadata_ignored" | "metadata_override">) => {
    if (!sessionId) return;
    const updated = await runAction("metadata", async () => {
      const r = await api(`/api/session/${sessionId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(nextState),
      });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as SessionInfo;
    });
    if (!updated) return;
    setSession(updated);
    if (hasDatasetContext) await scanDataset(updated.session_id, updated);
  };

  const ignoreMetadataSelection = async () => {
    await refreshMetadataState({ metadata_ignored: true, metadata_override: {} });
  };

  const restoreMetadataDetection = async () => {
    await refreshMetadataState({ metadata_ignored: false, metadata_override: {} });
  };

  const prepareMetadataChange = () => {
    const table = metadataProfile?.selected_table || "";
    const sampleCol = metadataProfile?.sample_id_col || "sample_id";
    const labelCol = metadataProfile?.label_col || "label";
    setPromptDraft(`/metadata use ${table ? `"${table}"` : "<table>"} ${sampleCol} ${labelCol}`);
    requestConversationBottom();
  };

  const appendCommandReply = (conversationId: string, title: string, body: string) => {
    appendAgentMessage(title, body, conversationId);
    requestConversationBottom();
  };

  const explainMissingSourceForCommand = (conversationId: string, commandLabel = "/plan") => {
    setSourcesOpen(true);
    focusSourceInput();
    appendCommandReply(
      conversationId,
      "Attach source",
      [
        `\`${commandLabel}\` needs an active dataset source before I can build a real analysis plan.`,
        "Paste or choose a local dataset folder in Sources. I will scan it automatically and populate the Plan panel.",
      ].join("\n\n")
    );
  };

  const ensureCommandSessionWithSource = async (): Promise<string | null> => {
    if (sessionId && hasDatasetContext) return sessionId;
    const candidatePath =
      session?.active_path ||
      dataSources[0]?.path ||
      activeWorkspaceId ||
      results?.source_paths?.[0] ||
      "";
    if (!candidatePath) return null;
    const payload = await addSourcePath(candidatePath);
    return payload?.session?.session_id || sessionId || null;
  };


  const clearForceStopTimer = () => {
    if (forceStopTimerRef.current !== null) {
      window.clearTimeout(forceStopTimerRef.current);
      forceStopTimerRef.current = null;
    }
    if (forceStopAutoTimerRef.current !== null) {
      window.clearTimeout(forceStopAutoTimerRef.current);
      forceStopAutoTimerRef.current = null;
    }
  };

  const clearStaleJobState = () => {
    currentJobIdRef.current = null;
    currentJobConfirmedRef.current = false;
    setJobId(null);
    setJobStatus("");
    setRunCancelRequested(false);
    setRunForceStopAvailable(false);
    clearForceStopTimer();
  };

  const forceQuitLocalRun = async (forcedJobId = jobId, automatic = false) => {
    const targetJobId = forcedJobId;
    setRunForceStopAvailable(false);
    setRunCancelRequested(true);
    clearForceStopTimer();
    setJobStatus("cancelled");
    setJobId(null);
    setEvents((prev) =>
      appendLiveRunEvent(prev, {
        kind: "cancel_requested",
        message: automatic
          ? "Safe stop is still waiting, so Liquid Agent is marking this run cancelled and keeping the local web service open."
          : "Cancel requested for the current run. The local web service remains open.",
      })
    );
    appendAgentMessage(
      "Run stopped",
      automatic
        ? "The run did not reach a safe cancellation checkpoint quickly, so Liquid Agent marked this run cancelled and kept the local web service open. You can continue from saved checkpoints or ask to restart from scratch for a fresh output directory."
        : "The current run was cancelled. The local web service remains open, so you can ask a new question, rerun the plan, continue from checkpoints, or restart from scratch."
    );
    try {
      if (targetJobId) {
        await api(`/api/jobs/${encodeURIComponent(targetJobId)}/cancel?force=1`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ force: true }),
        });
        return;
      }
    } catch {
      // If the cancel request itself fails, the local UI is still released so
      // the user can continue the conversation instead of being stuck.
    }
  };

  const cancelCurrentRun = async () => {
    const targetJobId = jobId;
    if (!targetJobId || runCancelRequested) return;
    setRunCancelRequested(true);
    setRunForceStopAvailable(false);
    clearForceStopTimer();
    try {
      const r = await api(`/api/jobs/${targetJobId}/cancel`, { method: "POST" });
      if (!r.ok) throw new Error(await r.text());
      setJobStatus("cancelling");
      setEvents((prev) =>
        appendLiveRunEvent(prev, {
          kind: "cancel_requested",
          message: "Stop requested. Waiting for the current safe checkpoint; completed outputs stay resumable.",
        })
      );
      setRunForceStopAvailable(true);
      forceStopAutoTimerRef.current = window.setTimeout(() => {
        forceStopAutoTimerRef.current = null;
        void forceQuitLocalRun(targetJobId, true);
      }, 3000);
    } catch (exc) {
      setError(prettyError(exc));
      setRunCancelRequested(false);
      setRunForceStopAvailable(false);
      clearForceStopTimer();
    }
  };

  const startAutopilot = async (
    targetSessionId = sessionId,
    taskKeyOverride?: string | null,
    conversationId = activeConversationId,
    executionMode: "single" | "autopilot" = "single"
  ) => {
    if (runIsActive) {
      if (runForceStopAvailable) {
        await forceQuitLocalRun();
      } else {
        await cancelCurrentRun();
      }
      return;
    }
    if (!targetSessionId) {
      setError("Attach a dataset or source before starting a run.");
      return;
    }
    const taskKey = taskKeyOverride || runnableTaskKeyForPlan(activePlanSnapshot?.payload || null);
    if (executionMode === "single" && !taskKey) {
      setError("No runnable step is available in the current plan. Ask for a focused follow-up plan or attach more data.");
      return;
    }
    const threadQuery = conversationId ? `?thread_id=${encodeURIComponent(conversationId)}` : "";
    const job = await runAction(executionMode === "autopilot" ? "autopilot" : "task-run", async () => {
      const endpoint = executionMode === "autopilot"
        ? `/api/session/${targetSessionId}/autopilot${threadQuery}`
        : `/api/session/${targetSessionId}/tasks/${encodeURIComponent(String(taskKey))}/job${threadQuery}`;
      const r = await api(endpoint, { method: "POST" });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as { job_id: string; status: JobStatus };
    });
    if (job) {
      if (conversationId) watchTask(conversationId, job.job_id);
      setEvents([]);
      setJobHeartbeatMessage("");
      currentJobConfirmedRef.current = true;
      completedJobIdsRef.current.delete(job.job_id);
      setJobId(job.job_id);
      setJobStatus(job.status || "queued");
      setRunCancelRequested(false);
      setRunForceStopAvailable(false);
      clearForceStopTimer();
      setTraceOpen(false);
      runSummaryAppendedRef.current = false;
    }
  };

  const rememberResultsSnapshot = (
    payload: ResultsPayload,
    targetSessionId = sessionId,
    selectedPath?: string | null
  ) => {
    if (payload.artifacts.length === 0) return;
    const snapshot = createResultsSnapshot(payload, targetSessionId, selectedPath);
    setResultsHistory((prev) => {
      const withoutDuplicate = prev.filter((item) => item.signature !== snapshot.signature && item.id !== snapshot.id);
      return [snapshot, ...withoutDuplicate].slice(0, 30);
    });
    setActiveResultsSnapshotId(snapshot.id);
    setManualResultsSnapshotId(null);
  };

  const applyResultsPayload = (
    payload: ResultsPayload,
    targetSessionId = sessionId,
    options?: { preserveCurrentSelection?: boolean }
  ) => {
    resultsApplyVersionRef.current += 1;
    manualResultsSnapshotSelectionRef.current = false;
    setManualResultsSnapshotId(null);
    const sanitizedPayload = sanitizeResultsPayload(payload);
    if (sanitizedPayload.artifacts.length === 0) {
      selectedArtifactPathRef.current = null;
      filePreviewRequestRef.current += 1;
      setResults(null);
      setResultsSessionId(targetSessionId || null);
      setResultsHistory([]);
      setActiveResultsSnapshotId(null);
      setManualResultsSnapshotId(null);
      setSelectedArtifact(null);
      setPreferredReportArtifact(null);
      setResultsReportMode(false);
      setFilePreview(null);
      setFilePreviewError(null);
      setFilePreviewLoadingPath(null);
      setDismissedArtifactPaths([]);
      setResultsOpen(true);
      setRightPanelMode("results");
      return;
    }
    const primaryReport = pickPrimaryReportArtifact(sanitizedPayload.artifacts);
    const currentSelectedPath = options?.preserveCurrentSelection ? selectedArtifactPathRef.current : null;
    const currentSelectedArtifact = currentSelectedPath
      ? sanitizedPayload.artifacts.find((artifact) => artifact.path === currentSelectedPath) || null
      : null;
    const nextSelected = currentSelectedArtifact || primaryReport || pickDefaultArtifact(sanitizedPayload.artifacts);
    if (nextSelected && isConsolidatedReportArtifact(nextSelected)) {
      setPreferredReportArtifact(nextSelected);
      setResultsReportMode(true);
      suppressArtifactSelectionUntilRef.current = Date.now() + 1200;
    } else if (!options?.preserveCurrentSelection) {
      setPreferredReportArtifact(null);
      setResultsReportMode(false);
    }
    selectedArtifactPathRef.current = nextSelected?.path || null;
    setResults(sanitizedPayload);
    setResultsSessionId(targetSessionId || null);
    setSelectedArtifact(nextSelected);
    setFilePreview((current) => (current && nextSelected && current.path === nextSelected.path ? current : null));
    rememberResultsSnapshot(sanitizedPayload, targetSessionId, nextSelected?.path || null);
    setResultsOpen(true);
    setRightPanelMode("results");
    if (nextSelected && !nextSelected.mime.startsWith("image/")) {
      void loadFilePreview(nextSelected, targetSessionId || sessionId || null, { auto: true, force: true });
    }
  };

  const restoreResultsSnapshot = (snapshot: ResultsSnapshot, options?: { manual?: boolean }) => {
    resultsApplyVersionRef.current += 1;
    manualResultsSnapshotSelectionRef.current = Boolean(options?.manual);
    setManualResultsSnapshotId(options?.manual ? snapshot.id : null);
    const sanitizedSnapshot = sanitizeResultsSnapshot(snapshot);
    if (!sanitizedSnapshot) {
      setResultsHistory((prev) => prev.filter((item) => item.id !== snapshot.id));
      return;
    }
    const sanitizedPayload = sanitizedSnapshot.payload;
    const primaryReport = pickPrimaryReportArtifact(sanitizedPayload.artifacts);
    const nextSelected =
      primaryReport ||
      sanitizedPayload.artifacts.find((artifact) => artifact.path === sanitizedSnapshot.selectedArtifactPath) ||
      pickDefaultArtifact(sanitizedPayload.artifacts);
    if (nextSelected && isConsolidatedReportArtifact(nextSelected)) {
      setPreferredReportArtifact(nextSelected);
      setResultsReportMode(true);
      suppressArtifactSelectionUntilRef.current = Date.now() + 1200;
    } else {
      setPreferredReportArtifact(null);
      setResultsReportMode(false);
    }
    const previewSessionId = sanitizedSnapshot.sessionId || resultsSessionId;
    selectedArtifactPathRef.current = nextSelected?.path || null;
    setActiveResultsSnapshotId(sanitizedSnapshot.id);
    setResults(sanitizedPayload);
    setResultsSessionId(previewSessionId);
    setSelectedArtifact(nextSelected || null);
    setFilePreview(null);
    setResultsHistory((prev) => prev.map((item) => (item.id === snapshot.id ? sanitizedSnapshot : item)));
    setResultsOpen(true);
    setRightPanelMode("results");
    if (nextSelected && previewSessionId && !nextSelected.mime.startsWith("image/")) {
      void loadFilePreview(nextSelected, previewSessionId, { auto: true, force: true });
    }
    setPendingResultsDeleteId(null);
  };

  const removeResultsSnapshotFromUi = (snapshotId: string) => {
    const snapshot = resultsHistory.find((item) => item.id === snapshotId);
    const nextHistory = resultsHistory.filter((item) => item.id !== snapshotId);
    setResultsHistory(nextHistory);
    setPendingResultsDeleteId(null);
    if (manualResultsSnapshotId === snapshotId) setManualResultsSnapshotId(null);
    if (snapshot && snapshot.id === activeResultsSnapshot?.id) {
      const nextSnapshot = nextHistory[0];
      if (nextSnapshot) {
        restoreResultsSnapshot(nextSnapshot);
      } else {
        selectedArtifactPathRef.current = null;
        filePreviewRequestRef.current += 1;
        setActiveResultsSnapshotId(null);
        setManualResultsSnapshotId(null);
        setResults(null);
        setResultsSessionId(null);
        setSelectedArtifact(null);
        setPreferredReportArtifact(null);
        setResultsReportMode(false);
        setFilePreview(null);
        setFilePreviewError(null);
        setFilePreviewLoadingPath(null);
      }
    }
  };

  const deleteResultsSnapshot = async (snapshotId: string) => {
    const snapshot = resultsHistory.find((item) => item.id === snapshotId);
    if (!snapshot) {
      removeResultsSnapshotFromUi(snapshotId);
      return;
    }
    const selectedFromSnapshot = snapshot.selectedArtifactPath
      ? snapshot.payload.artifacts.find((artifact) => artifact.path === snapshot.selectedArtifactPath) || null
      : null;
    const deleteArtifact =
      pickPrimaryReportArtifact(snapshot.payload.artifacts) ||
      selectedFromSnapshot ||
      pickDefaultArtifact(snapshot.payload.artifacts);
    const deleteSessionIds = Array.from(new Set([sessionId, snapshot.sessionId].filter(Boolean))) as string[];
    if (deleteArtifact && !deleteSessionIds.length) {
      setError("Cannot delete result files until the current workspace session is connected.");
      return;
    }
    if (deleteArtifact && deleteSessionIds.length) {
      const response = await runAction("delete-results", async () => {
        let lastError = "";
        for (const deleteSessionId of deleteSessionIds) {
          const r = await api(`/api/session/${deleteSessionId}/results`, {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: deleteArtifact.path }),
          });
          if (r.ok) return (await r.json()) as DeleteResultsResponse;
          lastError = await r.text();
        }
        throw new Error(lastError || "Could not delete result files.");
      });
      if (!response) return;
      if (response.errors?.length) {
        setError(`Could not delete result files: ${response.errors.slice(0, 2).join("; ")}`);
        return;
      }
    }
    removeResultsSnapshotFromUi(snapshotId);
  };

  const requestResultsSnapshotDelete = (snapshotId: string) => {
    if (pendingResultsDeleteId === snapshotId) {
      void deleteResultsSnapshot(snapshotId);
      return;
    }
    setPendingResultsDeleteId(snapshotId);
  };

  const loadResults = async (
    targetSessionId = sessionId,
    options?: { quietEmpty?: boolean }
  ) => {
    if (!targetSessionId) return;
    const owner = conversationIdentityRef.current;
    const resultsRequestVersion = resultsApplyVersionRef.current + 1;
    resultsApplyVersionRef.current = resultsRequestVersion;
    const previewRequestAtStart = filePreviewRequestRef.current;
    const payload = await runAction("results", async () => {
      const r = await api(`/api/session/${targetSessionId}/results`);
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as ResultsPayload;
    });
    if (owner !== conversationIdentityRef.current || resultsRequestVersion !== resultsApplyVersionRef.current) return;
    if (payload) {
      const sanitized = sanitizeResultsPayload(payload);
      if (options?.quietEmpty && sanitized.artifacts.length === 0) return;
      applyResultsPayload(payload, targetSessionId, {
        preserveCurrentSelection: filePreviewRequestRef.current !== previewRequestAtStart,
      });
      return sanitized;
    }
  };

  const refreshDropletReviewResults = async (saved: DropletReviewSaved) => {
    const owner = dropletReview;
    if (!owner || conversationIdentityRef.current !== owner.conversationId) return;
    const fresh = await loadResults(owner.sessionId);
    if (!fresh || fresh.conversation_id !== owner.conversationId || conversationIdentityRef.current !== owner.conversationId) return;
    const matches = fresh.artifacts.filter(artifact => artifact.id === saved.report_artifact_id && isReportTextArtifact(artifact) && !isBackendOnlyArtifact(artifact));
    if (matches.length === 1) await loadFilePreview(matches[0], owner.sessionId, { user: true });
  };

  useEffect(() => {
    const latestSnapshot = resultsHistory[0];
    if (!latestSnapshot || manualResultsSnapshotSelectionRef.current) return;
    if (latestSnapshot.signature && latestSnapshot.signature !== activeResultsSignature) {
      restoreResultsSnapshot(latestSnapshot);
    }
  }, [activeResultsSignature, resultsHistory]);

  useEffect(() => {
    if (runIsActive && visibleRunEvents.length > 0) setTraceOpen(true);
  }, [runIsActive, visibleRunEvents.length]);

  const refreshNextPlanAfterResults = async (targetSessionId = sessionId) => {
    if (!targetSessionId) return;
    const payload = await scanDataset(targetSessionId);
    const taskCount = payload?.plan?.tasks?.length || 0;
    if (!payload?.plan || taskCount === 0) return;
    const recommendedTask = payload.plan.recommended_task_key
      ? payload.plan.tasks?.find((task) => task.key === payload.plan?.recommended_task_key)
      : undefined;
    const planNote = resultDrivenPlanNote(payload.plan);
    appendAgentMessage(
      "Next plan",
      [
        "I regenerated the plan from the latest results.",
        recommendedTask
          ? `Recommended next task: **${recommendedTask.title}**.`
          : planNote || "No automatic next analysis task was selected from the current source.",
        recommendedTask
          ? "If this looks right, continue from the Plan panel. If not, tell me what to change and I will revise the plan."
          : "Attach analyzable inputs or ask for a specific follow-up question to generate a new actionable plan.",
      ].filter(Boolean).join("\n\n")
    );
  };

  const completeCurrentJobFromEvent = async (
    doneEvent: JobEvent,
    finishedEvent?: JobEvent | null,
    options?: { appendEvents?: boolean; jobId?: string | null; targetSessionId?: string | null }
  ) => {
    const completedJobId = options?.jobId || null;
    if (completedJobId) {
      if (completedJobIdsRef.current.has(completedJobId)) return;
      completedJobIdsRef.current.add(completedJobId);
    }
    const finalStatus = String(doneEvent.job_status || doneEvent.status || "completed") as JobStatus;
    setJobStatus(finalStatus);
    setJobHeartbeatMessage("");
    setRunCancelRequested(false);
    setRunForceStopAvailable(false);
    clearForceStopTimer();
    setJobId(null);
    if (options?.appendEvents !== false) {
      setEvents((prev) => {
        let next = prev;
        if (finishedEvent) next = appendLiveRunEvent(next, finishedEvent);
        next = appendLiveRunEvent(next, doneEvent);
        return compactCompletedRunEvents(next);
      });
    } else {
      setEvents((prev) => compactCompletedRunEvents(prev));
    }
    if (!runSummaryAppendedRef.current) {
      runSummaryAppendedRef.current = true;
      appendAgentMessage("Run summary", finishedEvent ? formatRunExecutionBrief(finishedEvent) : eventLabel(doneEvent));
    }
    const targetSessionId = options?.targetSessionId || sessionId;
    if (!targetSessionId) return;
    try {
      const r = await api(`/api/session/${targetSessionId}/results`);
      if (!r.ok) throw new Error(await r.text());
      const refreshedResults = (await r.json()) as ResultsPayload;
      applyResultsPayload(refreshedResults, targetSessionId);
      await refreshNextPlanAfterResults(targetSessionId);
    } catch (exc) {
      setError(`Run finished, but Results could not refresh automatically: ${prettyError(exc)}`);
    }
  };

  const generateMethodAdvice = async () => {
    if (!sessionId || !hasDatasetContext) {
      setError("Attach a dataset or source before generating method advice.");
      return;
    }
    appendAgentMessage(
      "Working",
      "Generating a method-advice report for the current source. I will refresh Results before marking it complete."
    );
    const payload = await runAction("method-advice", async () => {
      const r = await api(`/api/session/${sessionId}/methods/advice`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: "fragmentomics CNV methylation MethylBERT CelFEER UXM PureCN FACETS cfDNAFE variant cfRNA small RNA CTC proteomics methods",
          write_report: true,
          limit: 12,
        }),
      });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as {
        advice?: { methods?: Array<{ title?: string; key?: string; availability?: string }> };
        report?: { summary_json?: string; summary_md?: string; method_count?: number; summary_excerpt?: string };
      };
    });
    if (!payload) return;
    const topMethods = (payload.advice?.methods || [])
      .slice(0, 5)
      .map((method) => method.title || method.key)
      .filter(Boolean)
      .join(", ");
    const reportPath = payload.report?.summary_md || payload.report?.summary_json || "";
    await loadResults();
    setResultsOpen(true);
    setRightPanelMode("results");
    appendAgentMessage(
      "Method advice",
      [
        `Generated a method-advice report for the current liquid-biopsy source${dataSources.length > 1 ? " set" : ""}.`,
        topMethods ? `Top matched methods: ${topMethods}.` : "",
        reportPath ? `Report: ${reportPath}` : "",
      ]
        .filter(Boolean)
        .join("\n")
    );
  };

  const executeClientPrompt = async (
    prompt: string,
    _nextMessages: ChatMessage[],
    conversationId: string
  ): Promise<boolean> => {
    const cleanPrompt = prompt.trim();
    const lowerPrompt = cleanPrompt.toLowerCase();
    const command = lowerPrompt.split(/\s+/)[0] || "";
    if (command === "/help") {
      appendCommandReply(
        conversationId,
        "Commands",
        [
          "Available local commands:",
          ...SLASH_COMMANDS.map((item) => `- \`${item.command}\` — ${item.detail}`),
          "",
          "You can also write a normal instruction such as “make a new plan again” when a source is attached.",
        ].join("\n")
      );
      return true;
    }
    if (command === "/sources") {
      setSourcesOpen(true);
      focusSourceInput();
      appendCommandReply(conversationId, "Sources", "Sources is open. Paste a folder path or choose a local folder.");
      return true;
    }
    // All scientific intent, including /plan, /run and ordinary language such
    // as "run it", is resolved by the shared LLM-first backend graph. Keeping
    // those decisions here previously made Web less capable than the CLI.
    if (command === "/methods") {
      const targetSessionId = await ensureCommandSessionWithSource();
      if (!targetSessionId) {
        explainMissingSourceForCommand(conversationId, "/methods");
        return true;
      }
      await generateMethodAdvice();
      return true;
    }
    return false;
  };

  const askAboutSelectedSkill = async () => {
    if (!selectedSkill || interactionLocked) return;
    const conversationId = activeConversationId || createConversation("Skills", activeWorkspaceId);
    // Display and submit the same question: otherwise history synchronization
    // mistakes a hidden expanded prompt for a user edit and restarts the thread.
    const prompt = `How should I use this skill: ${selectedSkill.title}? Skill: ${selectedSkill.source}:${selectedSkill.skill_id}. Explain its role and suggest one next action without running analysis.`;
    const baseMessages = activeConversationId ? messages : [];
    const nextMessages: ChatMessage[] = [...baseMessages, { role: "user", body: prompt }];
    setMessages(nextMessages);
    updateConversationMessages(conversationId, nextMessages);
    requestConversationBottom();
    await sendMessage(prompt, nextMessages, conversationId);
  };

  const loadFilePreview = async (
    artifact: Artifact,
    overrideSessionId?: string | null,
    options?: { auto?: boolean; force?: boolean; user?: boolean }
  ) => {
    const previewSessionId = overrideSessionId || resultsActionSessionId;
    if (!previewSessionId) return;
    if (!options?.user && !options?.force && Date.now() < suppressArtifactSelectionUntilRef.current) return;
    if (options?.auto && !options.force && selectedArtifactPathRef.current && selectedArtifactPathRef.current !== artifact.path) return;
    if (options?.user) {
      setPreferredReportArtifact(null);
      setResultsReportMode(false);
    } else if (isConsolidatedReportArtifact(artifact)) {
      setPreferredReportArtifact(artifact);
      setResultsReportMode(true);
    }
    const requestId = filePreviewRequestRef.current + 1;
    filePreviewRequestRef.current = requestId;
    selectedArtifactPathRef.current = artifact.path;
    setSelectedArtifact(artifact);
    setResultsOpen(true);
    setFilePreview(null);
    setFilePreviewError(null);
    if (artifact.mime.startsWith("image/") || isPdfArtifact(artifact)) {
      setFilePreviewLoadingPath(null);
      return;
    }
    setFilePreviewLoadingPath(artifact.path);
    try {
      const r = await api(`/api/session/${previewSessionId}/file?path=${encodeURIComponent(artifact.path)}`);
      if (!r.ok) throw new Error(await r.text());
      const payload = (await r.json()) as FilePreview;
      if (filePreviewRequestRef.current === requestId && selectedArtifactPathRef.current === artifact.path) {
        setFilePreview({ ...payload, path: artifact.path });
      }
    } catch (exc) {
      if (filePreviewRequestRef.current === requestId && selectedArtifactPathRef.current === artifact.path) {
        setFilePreviewError(prettyError(exc));
      }
    } finally {
      if (filePreviewRequestRef.current === requestId && selectedArtifactPathRef.current === artifact.path) {
        setFilePreviewLoadingPath(null);
      }
    }
  };

  const resolveResultArtifact: ArtifactLinkResolver = id => {
    if (!/^artifact:[a-f0-9]{16}$/.test(id) || !resultsPreviewSessionId || !displayResults || displayResults.conversation_id !== activeConversationId) return undefined;
    const matches = displayResults.artifacts.filter(artifact => artifact.id === id && !isBackendOnlyArtifact(artifact));
    if (matches.length !== 1) return undefined;
    const artifact = matches[0];
    return () => { void loadFilePreview(artifact, resultsPreviewSessionId, { user: true }); };
  };

  const resolveResultDownload = (target: string, reportPath?: string): { href: string; name: string } | undefined => {
    if (!resultsPreviewSessionId || !reportPath || displayResults?.conversation_id !== activeConversationId
        || !/\.(svg|pdf)$/i.test(target) || /^[a-z][a-z0-9+.-]*:/i.test(target)) return undefined;
    const normalize = (path: string) => {
      const parts: string[] = [];
      for (const part of path.replace(/\\/g, "/").split("/")) {
        if (part === "..") parts.pop(); else if (part && part !== ".") parts.push(part);
      }
      return parts.join("/");
    };
    const path = /^[\\/]/.test(target) ? target : reportPath.replace(/[^\\/]+$/, "") + target;
    const matches = (displayResults?.artifacts || []).filter(artifact => normalize(artifact.path) === normalize(path));
    if (matches.length !== 1) return undefined;
    const artifact = matches[0];
    return { href: `/api/session/${resultsPreviewSessionId}/artifact?path=${encodeURIComponent(artifact.path)}&download=true`, name: artifact.name };
  };

  useEffect(() => {
    if (!previewArtifact || !resultsPreviewSessionId) return;
    if (previewArtifact.mime.startsWith("image/") || isPdfArtifact(previewArtifact)) return;
    if (activeFilePreview?.path === previewArtifact.path) return;
    if (filePreviewLoadingPath === previewArtifact.path) return;
    const attemptKey = `${resultsPreviewSessionId}:${previewArtifact.path}`;
    if (autoPreviewAttemptRef.current === attemptKey) return;
    autoPreviewAttemptRef.current = attemptKey;
    void loadFilePreview(previewArtifact, resultsPreviewSessionId, { auto: true, force: true });
  }, [
    activeFilePreview?.path,
    filePreviewLoadingPath,
    previewArtifact?.mime,
    previewArtifact?.path,
    resultsPreviewSessionId,
  ]);

  const askAboutSelectedArtifact = async (mode: "ask" | "next") => {
    const targetSessionId = resultsActionSessionId;
    const targetArtifact = previewArtifact || selectedArtifact;
    if (!targetArtifact || interactionLocked || !targetSessionId) return;
    const prompt = buildArtifactFollowUpPrompt(targetArtifact, filePreview, mode);
    const visiblePrompt =
      mode === "next"
        ? `Use result for next step: ${artifactDisplayLabel(targetArtifact)}`
        : `Review result: ${artifactDisplayLabel(targetArtifact)}`;
    const conversationId = activeConversationId || createConversation("Results follow-up", activeWorkspaceId);
    const baseMessages = activeConversationId ? messages : [];
    const nextMessages: ChatMessage[] = [...baseMessages, { role: "user", body: visiblePrompt }];
    requestConversationBottom();
    setMessages(nextMessages);
    updateConversationMessages(conversationId, nextMessages);
    scheduleConversationBottomSettle();
    await sendMessage(prompt, nextMessages, conversationId, { targetSessionId });
  };

  const uploadAttachmentDrafts = async (files: AttachmentDraft[], targetSessionId: string): Promise<UploadedAttachment[]> => {
    if (!files.length) return [];
    const pending=files.filter(f=>!f.prepared);
    if(!pending.length)return files.map(f=>f.prepared!);
    const payload = await runAction("upload", async () => {
      const r = await api(`/api/session/${targetSessionId}/uploads`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          files: pending.map((file) => ({
            name: file.name,
            size: file.size,
            type: file.type,
            content_base64: file.dataUrl,
          })),
        }),
      });
      if (!r.ok) throw new Error(await r.text());
      return validatedUploadResponse(await r.json(),pending.length);
    });
    if(!payload||payload.length!==pending.length)return [];
    let index=0;return files.map(f=>f.prepared||payload[index++]);
  };

  const scrollConversationToBottom = (behavior: ScrollBehavior = "smooth") => {
    shouldStickToBottomRef.current = true;
    programmaticScrollUntilRef.current = Date.now() + 160;
    setShowJumpToBottom(false);
    const scroller = conversationScrollRef.current;
    if (scroller) {
      if (behavior === "auto") {
        scrollConversationElementToBottom();
        return;
      }
      scroller.scrollTo({ top: scroller.scrollHeight, behavior });
      return;
    }
    conversationEndRef.current?.scrollIntoView({ block: "end", behavior });
  };

  const handleConversationScroll = (event: UIEvent<HTMLDivElement>) => {
    const nearBottom = isNearScrollBottom(event.currentTarget);
    if (Date.now() < programmaticScrollUntilRef.current) {
      shouldStickToBottomRef.current = true;
      setShowJumpToBottom(false);
      return;
    }
    shouldStickToBottomRef.current = nearBottom;
    if (!nearBottom) forceScrollToBottomRef.current = false;
    setShowJumpToBottom(!nearBottom);
  };

  const jumpToLatestMessage = () => {
    shouldStickToBottomRef.current = true;
    forceScrollToBottomRef.current = true;
    scrollConversationToBottom("auto");
    setShowJumpToBottom(false);
    scheduleConversationBottomSettle();
    scrollConversationToBottom("smooth");
    window.setTimeout(() => scrollConversationToBottom("auto"), 260);
  };

  const jumpToLatestMessageFromButton = (event: MouseEvent<HTMLButtonElement>) => {
    const scroller = event.currentTarget
      .closest(".conversation-pane")
      ?.querySelector<HTMLDivElement>(".conversation-scroll");
    if (scroller) {
      scroller.scrollTop = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
    }
    jumpToLatestMessage();
  };

  const submitPrompt = async (event?: FormEvent, regionMessage?: {question:string;files:AttachmentDraft[]}) => {
    event?.preventDefault();
    const attachmentDrafts=regionMessage?.files||attachmentDraftsRef.current;
    const typedPrompt = (regionMessage?.question??promptDraft).trim();
    if (assistantPending && typedPrompt) {
      if (!agentCanSteer || !agentJobRef.current || !activeConversationId) return;
      try {
        const response = await api(`/api/agent/threads/${activeConversationId}/steer`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: typedPrompt }),
        });
        if (!response.ok) throw new Error(await response.text());
        setMessages(current => {
          const next: ChatMessage[] = [...current, { role: "user", body: typedPrompt }];
          updateConversationMessages(activeConversationId, next);
          return next;
        });
        setPromptDraft("");
      } catch (exc) { setError(prettyError(exc)); }
      return;
    }
    if ((!typedPrompt && attachmentDrafts.length === 0) || isAnyBusy) return;
    const conversationId = activeConversationId || createConversation("New chat", activeWorkspaceId);
    const attachmentSummary = attachmentDrafts
      .map((file) => `${file.name} (${formatBytes(file.size)})`)
      .join(", ");
    const prompt = typedPrompt || "I attached local files. Please help me inspect them.";
    const visiblePrompt = attachmentSummary ? `${prompt}\n\nAttached: ${attachmentSummary}` : prompt;
    let nextMessages: ChatMessage[] = [...messages, { role: "user", body: visiblePrompt }];
    requestConversationBottom();
    setMessages(nextMessages);
    updateConversationMessages(conversationId, nextMessages);
    scheduleConversationBottomSettle();
    setPromptDraft("");
    setAttachmentDrafts([]);setAttachmentError("");
    if (fileInputRef.current) fileInputRef.current.value = "";

    if (attachmentDrafts.length === 0) {
      const handled = await executeClientPrompt(prompt, nextMessages, conversationId);
      if (handled) return;
    }

    let targetSessionId = sessionId;
    if (attachmentDrafts.length && !targetSessionId) {
      const created = await createSession({ preserveRunState: true, conversationId });
      targetSessionId = created?.session_id;
    }
    const uploaded = targetSessionId ? await uploadAttachmentDrafts(attachmentDrafts, targetSessionId) : [];
    if (uploaded.length !== attachmentDrafts.length) {
      setAttachmentDrafts(attachmentDrafts);setPromptDraft(typedPrompt);
      setMessages(messages);updateConversationMessages(conversationId,messages);
      setError("Attachments could not be uploaded. Your draft has been restored; retry before sending.");return;
    }
    const images = uploaded.filter(f=>f.mime.startsWith("image/"));
    const files = uploaded.filter(f=>!f.mime.startsWith("image/"));
    if (images.length || files.length) {
      nextMessages = [...messages, {role:"user",body:visiblePrompt,images,files}];
      setMessages(nextMessages);updateConversationMessages(conversationId,nextMessages);
    }
    await sendMessage(prompt, nextMessages, conversationId, { targetSessionId,
      imagePaths: images.map(f=>f.path), attachmentIds: files.map(f=>f.attachment_id!) });
  };

  const figureActions = (src:string):RegionActions => ({
    disabled:interactionLocked||Boolean(busy)||!activeConversationId,
    prepare:async bounds=>{
      const url=new URL(src,window.location.origin);
      if(url.origin!==window.location.origin||!/^\/api\/session\/[^/]+\/artifact$/.test(url.pathname))throw new Error("Only local result figures can retain data provenance.");
      const conversationId=activeConversationId;
      if(!conversationId)throw new Error("Open a conversation before selecting a figure.");
      // Crops belong to persistent conversations, not ephemeral server sessions.
      const response=await api(`/api/agent/threads/${encodeURIComponent(conversationId)}/figure-selection`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({path:url.searchParams.get("path"),bounds})});
      if(!response.ok){let detail;try{detail=(await response.json()).detail;}catch{detail="Region could not be prepared.";}throw new Error(detail);}
      if(conversationIdentityRef.current!==conversationId)throw new Error("The conversation changed; select the figure again.");
      return await response.json() as RegionAttachment;
    },
    submit:async (file,question)=>{
      if(file.conversation_id!==activeConversationId)throw new Error("This region belongs to a different conversation.");
      if(interactionLocked||busy||!activeConversationId)throw new Error("Wait for the current operation before sending a region.");
      if(!question&&attachmentDraftsRef.current.filter(f=>f.type.startsWith("image/")).length+(pendingAttachments.current.generation===attachmentGenerationRef.current?pendingAttachments.current.images:0)>=4)throw new Error("Attach at most four images per message. Remove one before adding this region.");
      const draft:AttachmentDraft={id:file.selection.selection_id,name:file.name,size:file.size_bytes,type:file.mime,prepared:file,dataUrl:`/api/agent/threads/${activeConversationId}/image?path=${encodeURIComponent(file.path)}`};
      if(question){
        // A local question sends just this region; existing unsent text/images are
        // retained, so another figure's context is never silently sent with it.
        const oldDraft=promptDraft,oldFiles=attachmentDraftsRef.current;
        void submitPrompt(undefined,{question,files:[draft]});
        setPromptDraft(oldDraft);setAttachmentDrafts(oldFiles);
      }else{setAttachmentError("");attachmentDraftsRef.current=[...attachmentDraftsRef.current,draft];setAttachmentDrafts(attachmentDraftsRef.current);document.querySelector<HTMLTextAreaElement>(".composer textarea")?.focus();}
    }
  });

  const publicationActions = (src: string): FigureExportActions | undefined => {
    let url: URL;
    try { url = new URL(src, window.location.origin); } catch { return undefined; }
    const endpoint = /^\/api\/session\/([^/]+)\/artifact$/.exec(url.pathname);
    const path = url.searchParams.get("path");
    const conversationId = activeConversationId;
    if (url.origin !== window.location.origin || !endpoint || !path || !/\.png$/i.test(path)
        || !conversationId || displayResults?.conversation_id !== conversationId) return undefined;
    const ownerSession = endpoint[1];
    const checkConversation = () => {
      if (conversationIdentityRef.current !== conversationId) throw new Error("The conversation changed. Reopen the figure before exporting.");
    };
    return {
      disabled: interactionLocked || Boolean(busy),
      inspect: async () => {
        const query = new URLSearchParams({ path, thread_id: conversationId });
        const response = await api(`/api/session/${ownerSession}/figure-export?${query}`);
        checkConversation();
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Figure export is unavailable.");
        return result;
      },
      create: async (format, source, options) => {
        checkConversation();
        const response = await api(`/api/session/${ownerSession}/figure-export`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ thread_id: conversationId, path, ...source, format, ...options }),
        });
        checkConversation();
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Figure export is unavailable.");
        applyResultsPayload(result.results as ResultsPayload, ownerSession, { preserveCurrentSelection: true });
        return { href: `/api/session/${ownerSession}/artifact?path=${encodeURIComponent(result.artifact.path)}&download=true`, name: result.artifact.name };
      },
    };
  };

  const startNewConversation = () => {
    setManualDatasetPath("");
    setNewChatOpen(true);
  };

  const linkSelectedTasks = async () => {
    if (linkingTasks || selectedTaskIds.length < 2) return;
    setLinkingTasks(true);
    const id = `linked-${crypto.randomUUID()}`;
    try {
      const response = await api("/api/conversations/link", {method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({conversation_id:id,source_ids:selectedTaskIds,
          titles:Object.fromEntries(conversations.filter(c=>selectedTaskIds.includes(c.id)).map(c=>[c.id,c.title]))})});
      if (!response.ok) throw new Error(await response.text());
      const linked = await response.json() as {sources:Array<{id:string;title:string}>};
      persistRunStateForConversation(activeConversationId);
      const prompt = t("Summarize each linked task, integrate their evidence and limitations, and prepare this conversation for combined questions. Do not run any analyses yet.");
      const initial:ChatMessage[] = [{role:"user",body:prompt}];
      const conversation:Conversation = {id,title:t("Linked tasks"),messages:initial,workspaceId:null,runState:null,linkedSources:linked.sources};
      conversationIdentityRef.current=id;
      setConversations(current=>[conversation,...current]);
      setActiveConversationId(id);
      setActiveWorkspaceId(null);
      detachActiveWorkspaceSession();
      setMessages(initial);
      setError(null);
      setEvents([]);
      setSelectingTasks(false);
      setSelectedTaskIds([]);
      requestConversationBottom();
      const created=await createSession({conversationId:id});
      if (!created) throw new Error("Could not open the linked conversation. Reopen it and ask to continue preparation.");
      await sendMessage(prompt,initial,id,{targetSessionId:created.session_id});
    } catch(exc) { setError(prettyError(exc)); }
    finally { setLinkingTasks(false); }
  };

  const startChatWithoutDataset = () => {
    createConversation("New chat", null);
    setActiveWorkspaceId(null);
    detachActiveWorkspaceSession();
    void createSession();
    setManualDatasetPath("");
    setNewChatOpen(false);
  };

  const startChatWithDataset = async (path: string) => {
    const cleanPath = path.trim();
    if (!cleanPath) return;
    setNewChatOpen(false);
    setSourcesOpen(true);
    setSourcePathDraft(cleanPath);
    await addSourcePath(cleanPath, undefined, { newChat: true });
  };

  const bindDatasetToConversation = async (path: string, conversationId = datasetBindConversationId) => {
    const cleanPath = path.trim();
    if (!cleanPath || !conversationId) return;
    setDatasetBindOpen(false);
    setDatasetBindConversationId(null);
    setSourcesOpen(true);
    await addSourcePath(cleanPath, undefined, { conversationId, replace: true });
  };

  const chooseDatasetFolder = async () => {
    setFolderPicker("chat");
  };

  const chooseSourceFolder = async () => {
    setFolderPicker("source");
  };

  const chooseDatasetForConversation = async () => {
    setFolderPicker("conversation");
  };

  const selectWorkspace = async (workspace: Workspace) => {
    setActiveWorkspaceId(workspace.id);
    const created = sessionId ? session : await createSession();
    const targetSessionId = sessionId || created?.session_id;
    if (!targetSessionId) return;
    const updated = await runAction("select-workspace", async () => {
      const r = await api(`/api/session/${targetSessionId}/dataset`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: workspace.path }),
      });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as SessionInfo;
    });
    if (updated) {
      setSession(updated);
      clearRunState();
    }
    return updated;
  };

  const submitFromKeyboard = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (isComposing || event.nativeEvent.isComposing) return;
    if (event.key !== "Enter" || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
    event.preventDefault();
    if (interactionLocked && !(assistantPending && agentJobRef.current)) return;
    event.currentTarget.form?.requestSubmit();
  };

  const runSlashCommand = async (command: string) => {
    if (isAnyBusy) return;
    const conversationId = activeConversationId || createConversation("New chat", activeWorkspaceId);
    const nextMessages: ChatMessage[] = [...messages, { role: "user", body: command }];
    requestConversationBottom();
    setMessages(nextMessages);
    updateConversationMessages(conversationId, nextMessages);
    scheduleConversationBottomSettle();
    setPromptDraft("");
    await executeClientPrompt(command, nextMessages, conversationId);
  };

  const stopAssistant = () => {
    if (runIsActive) {
      if (runCancelRequested || runForceStopAvailable) {
        void forceQuitLocalRun();
        return;
      }
      void cancelCurrentRun();
      return;
    }
    messageAbortRef.current?.abort();
  };

  const addAttachmentDrafts = (event: ChangeEvent<HTMLInputElement>) => {
    addFiles(Array.from(event.target.files || []));
    event.target.value = "";
  };
  const addFiles = (files: File[]) => {
    if (interactionLocked || assistantPending || !files.length) return;
    const generation = attachmentGenerationRef.current;
    if (pendingAttachments.current.generation !== generation) pendingAttachments.current = {generation, images:0, files:0, bytes:0};
    const pending = pendingAttachments.current;
    const staged = attachmentDraftsRef.current;
    const images = files.filter(f=>f.type.startsWith("image/")).length;
    const bytes = files.reduce((n,f)=>n+f.size,0);
    const fail = (message:string) => setAttachmentError(message);
    if (files.some(f=>f.size > (f.type.startsWith("image/") ? 20 : 50)*1024*1024)) {fail("An attachment exceeds the size limit (images 20 MB, files 50 MB).");return;}
    if (staged.filter(f=>f.type.startsWith("image/")).length + pending.images + images > 4) {fail("Image limit reached: four per message. Remove an image or send this message first.");return;}
    if (staged.length + pending.files + files.length > 16 || staged.reduce((n,f)=>n+f.size,0) + pending.bytes + bytes > 100*1024*1024) {fail("Attachment limit: 16 files and 100 MB per message. Remove a file or send this message first.");return;}
    pending.images += images; pending.files += files.length; pending.bytes += bytes;
    setAttachmentError("");
    void Promise.all(files.map(async (file) => ({
      id: `${file.name}-${file.size}-${file.lastModified}-${Math.random().toString(16).slice(2)}`,
      name:file.name, size:file.size, type:file.type, dataUrl:await readFileAsDataUrl(file),
    }))).then(next => {
      if (generation !== attachmentGenerationRef.current) return;
      // Reserve synchronously across chooser, paste, drop and region additions.
      const current=attachmentDraftsRef.current;
      if ([...current,...next].filter(f=>f.type.startsWith("image/")).length>4) {fail("Image limit reached: four per message. Remove an image or send this message first.");return;}
      attachmentDraftsRef.current=[...current,...next];
      setAttachmentDrafts(attachmentDraftsRef.current);
    }).catch(exc => {if(generation===attachmentGenerationRef.current)fail(prettyError(exc));})
      .finally(()=>{pending.images-=images;pending.files-=files.length;pending.bytes-=bytes;});
  };

  const beginEditMessage = (index: number, body: string) => {
    if (interactionLocked) return;
    setEditingIndex(index);
    setEditingDraft(body);
  };

  const cancelEditMessage = () => {
    setEditingIndex(null);
    setEditingDraft("");
  };

  const saveEditedMessage = async () => {
    if (editingIndex === null || !activeConversationId) return;
    const prompt = editingDraft.trim();
    if (!prompt) return;
    const nextMessages = messages.slice(0, editingIndex + 1).map((message, index) =>
      index === editingIndex ? { ...message, body: prompt } : message
    );
    requestConversationBottom();
    setMessages(nextMessages);
    updateConversationMessages(activeConversationId, nextMessages);
    setEditingIndex(null);
    setEditingDraft("");
    await sendMessage(prompt, nextMessages, activeConversationId, {imagePaths: nextMessages[nextMessages.length-1]?.images?.map(i=>i.path)});
  };

  const openLlmSelector = () => {
    setLlmMenuOpen((value) => !value);
  };

  const resetLlmKeyForm = (open = false) => {
    setLlmKeyDraft("");
    setLlmKeyNameDraft("");
    setLlmKeyEditId(null);
    setLlmKeyFormOpen(open);
    setLlmKeyError("");
  };

  const closeLlmKeyManager = () => {
    setLlmOpen(false);
    setLlmManageMode(false);
    resetLlmKeyForm();
  };

  const openLlmKeyManager = async () => {
    setLlmMenuOpen(false);
    setLlmManageMode(true);
    const provider = currentProvider === "gemini" ? "gemini" : "openai";
    setSelectedLlm(llmChoices.find((choice) => choice.provider === provider && choice.model === modelSelection)
      || (provider === "gemini" ? DEFAULT_GEMINI_LLM : DEFAULT_LLM));
    try {
      const config = await loadLlmConfig();
      resetLlmKeyForm(!config?.providers?.[provider]?.api_keys?.length);
      setLlmOpen(true);
    } catch (exc) {
      setError(prettyError(exc));
    }
  };

  const loadLlmConfig = async () => {
    const r = await api("/api/llm/config");
    if (!r.ok) return null;
    const payload = (await r.json()) as LlmConfigPayload;
    setLlmConfig(payload);
    return payload;
  };

  const loadLocalCatalog = async () => {
    try {
      const r = await api("/api/llm/local/catalog");
      if (!r.ok) return null;
      const payload = parseLocalCatalog(await r.json());
      setLocalCatalog(payload);
      return payload;
    } catch {
      // A failed optional catalog must not unmount the conversation workspace.
      // The library's own request displays an error when the user opens it.
      return null;
    }
  };

  const localCatalogAction = async (identifier: string, action: "pause" | "resume" | "abandon" | "install") => {
    try {
      const suffix = action === "abandon" ? "download" : action;
      const r = await api(`/api/llm/local/catalog/${encodeURIComponent(identifier)}/${suffix}`, { method: action === "abandon" ? "DELETE" : "POST" });
      if (!r.ok) throw new Error(await r.text());
      const payload = parseLocalCatalog(await r.json());
      setLocalCatalog(payload);
      if (payload.models.some(model => model.installed)) await loadLlmConfig();
    } catch (exc) {
      setError(prettyError(exc));
      await loadLocalCatalog();
    }
  };

  const savedLlmEntry = (provider: string) => llmConfig?.providers?.[provider];

  const activateLlmChoice = async (choice: LlmChoice, apiKey = "", propagateError = false) => {
    const saved = await runAction("llm", async () => {
      const r = await api("/api/llm/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: choice.provider, model: choice.model, api_key: apiKey }),
      });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as LlmConfigPayload;
    }, propagateError);
    if (!saved) return false;
    setLlmConfig(saved);
    const created = sessionId ? undefined : await createSession();
    const targetSessionId = sessionId || created?.session_id;
    if (!targetSessionId) return false;
    const updated = await runAction("llm", async () =>
      patchSession({ llm_provider: choice.provider, llm_model: choice.model, llm_api_key: null, llm_base_url: null, llm_model_path: null }, targetSessionId), propagateError
    );
    if (updated) setSession(updated);
    return Boolean(updated);
  };

  const toggleLeftRail = () => {
    setLeftCollapsed((value) => !value);
  };

  const openPortalHome = () => {
    const portal = window.open("https://lcrc-ai.github.io/liquid-agent-wiki/", "_blank", "noopener,noreferrer");
    if (portal) portal.opener = null;
  };

  const focusSourceInput = () => {
    setSourcesOpen(true);
    window.setTimeout(() => sourcePathInputRef.current?.focus(), 80);
  };

  const selectLlmChoice = async (choice: LlmChoice, propagateError = false) => {
    setLlmMenuOpen(false);
    setLlmManageMode(false);
    setSelectedLlm(choice);
    resetLlmKeyForm();
    const config = llmConfig || await loadLlmConfig();
    const saved = config?.providers?.[choice.provider];
    if (choice.provider === "local" || saved?.api_key_configured) {
      const activated = await activateLlmChoice(choice, "", propagateError);
      if (activated && choice.provider === "local" && reviewedLocalIds.has(choice.model)) {
        const response = await api(`/api/llm/local/catalog/${encodeURIComponent(choice.model)}/acknowledge`, { method: "POST" });
        if (response.ok) {
          try { setLocalCatalog(parseLocalCatalog(await response.json())); }
          catch { setError(t("Local request failed.")); }
        }
      }
      return activated;
    }
    resetLlmKeyForm(!saved?.api_keys?.length);
    setLlmOpen(true);
  };

  const finishPendingLlmSelection = async (config: LlmConfigPayload) => {
    if (llmManageMode || !config.providers?.[selectedLlm.provider]?.api_key_configured) return;
    try {
      if (await activateLlmChoice(selectedLlm, "", true)) closeLlmKeyManager();
    } catch (exc) {
      setLlmKeyError(prettyError(exc));
    }
  };

  const mutateLlmKey = async (path: string, method: "POST" | "PATCH" | "DELETE", body?: Record<string, unknown>) => {
    setLlmKeyError("");
    try {
      const updated = await runAction("llm", async () => {
        const r = await api(path, {
          method,
          ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
        });
        if (!r.ok) throw new Error(await r.text());
        return (await r.json()) as LlmConfigPayload;
      }, true);
      if (updated) setLlmConfig(updated);
      return updated;
    } catch (exc) {
      setLlmKeyError(prettyError(exc));
      return undefined;
    }
  };

  const saveLlmKey = async () => {
    const name = llmKeyNameDraft.trim();
    const apiKey = llmKeyDraft.trim();
    if (!name) {
      setLlmKeyError(t("Give this API key a name."));
      return;
    }
    if (!llmKeyEditId && !apiKey) {
      setLlmKeyError(t("Enter an API key for the selected provider."));
      return;
    }
    const body: Record<string, unknown> = { name, ...(apiKey ? { api_key: apiKey } : {}) };
    const updated = llmKeyEditId
      ? await mutateLlmKey(`/api/llm/keys/${encodeURIComponent(selectedLlm.provider)}/${encodeURIComponent(llmKeyEditId)}`, "PATCH", body)
      : await mutateLlmKey("/api/llm/keys", "POST", { ...body, provider: selectedLlm.provider });
    if (!updated) return;
    resetLlmKeyForm();
    await finishPendingLlmSelection(updated);
  };

  const setDefaultLlmKey = async (key: LlmApiKey) => {
    const updated = await mutateLlmKey(`/api/llm/keys/${encodeURIComponent(selectedLlm.provider)}/${encodeURIComponent(key.id)}`, "PATCH", { is_default: true });
    if (updated) await finishPendingLlmSelection(updated);
  };

  const editLlmKey = (key: LlmApiKey) => {
    setLlmKeyEditId(key.id);
    setLlmKeyNameDraft(key.name);
    setLlmKeyDraft("");
    setLlmKeyError("");
    setLlmKeyFormOpen(true);
  };

  const deleteLlmKey = async (key: LlmApiKey) => {
    const updated = await mutateLlmKey(`/api/llm/keys/${encodeURIComponent(selectedLlm.provider)}/${encodeURIComponent(key.id)}`, "DELETE");
    if (!updated) return;
    if (llmKeyEditId === key.id) resetLlmKeyForm();
    if (!updated.providers?.[selectedLlm.provider]?.api_keys?.length) resetLlmKeyForm(true);
  };

  useEffect(() => {
    if (llmOpen && llmKeyFormOpen) llmKeyNameRef.current?.focus();
  }, [llmOpen, llmKeyFormOpen, llmKeyEditId]);

  useEffect(() => {
    if (!error || errorHovered) return undefined;
    const timer = window.setTimeout(() => setError(null), 10000);
    return () => window.clearTimeout(timer);
  }, [error, errorHovered]);

  useEffect(() => {
    if (!sourceError || sourceErrorHovered) return undefined;
    const timer = window.setTimeout(() => setSourceError(null), 10000);
    return () => window.clearTimeout(timer);
  }, [sourceError, sourceErrorHovered]);

  useEffect(() => {
    void loadSkillLibrary();
    void loadLlmConfig();
    void loadLocalCatalog();
  }, []);

  useEffect(() => {
    const active = localCatalog?.models.some(model => ["preparing", "downloading", "finalizing", "cancelling"].includes(model.status));
    if (!active && !llmMenuOpen) return undefined;
    const timer = window.setInterval(() => { void loadLocalCatalog(); }, active ? 700 : 2500);
    return () => window.clearInterval(timer);
  }, [Boolean(localCatalog?.models.some(model => ["preparing", "downloading", "finalizing", "cancelling"].includes(model.status))), llmMenuOpen]);

  useEffect(() => {
    if (!skillStatus) return undefined;
    const timer = window.setTimeout(() => setSkillStatus(""), 8000);
    return () => window.clearTimeout(timer);
  }, [skillStatus]);

  useEffect(() => {
    const updateViewport = () => setViewportWidth(window.innerWidth);
    window.addEventListener("resize", updateViewport);
    return () => window.removeEventListener("resize", updateViewport);
  }, []);

  useEffect(() => {
    const closeMenu = (event: Event) => {
      if (!llmMenuOpen) return;
      if (localModelsOpen) return;
      const target = event.target;
      if (target instanceof Node && llmSwitcherRef.current?.contains(target)) return;
      setLlmMenuOpen(false);
    };
    document.addEventListener("mousedown", closeMenu);
    document.addEventListener("touchstart", closeMenu);
    return () => {
      document.removeEventListener("mousedown", closeMenu);
      document.removeEventListener("touchstart", closeMenu);
    };
  }, [llmMenuOpen, localModelsOpen]);

  useEffect(() => {
    if (!pendingResultsDeleteId) return undefined;
    const cancelPendingDelete = (event: Event) => {
      const target = event.target;
      if (
        target instanceof Element &&
        target.closest(`[data-results-snapshot-id="${pendingResultsDeleteId}"]`)
      ) {
        return;
      }
      setPendingResultsDeleteId(null);
    };
    document.addEventListener("mousedown", cancelPendingDelete);
    document.addEventListener("touchstart", cancelPendingDelete);
    return () => {
      document.removeEventListener("mousedown", cancelPendingDelete);
      document.removeEventListener("touchstart", cancelPendingDelete);
    };
  }, [pendingResultsDeleteId]);

  useEffect(() => {
    if (restoredRef.current) return;
    restoredRef.current = true;
    setUiStateHydrated(true);
    if (uiStateWasResetOnLoad) return;
    try {
      const raw = window.localStorage.getItem(UI_STATE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw) as {
        conversations?: Conversation[];
        trashedConversations?: TrashedConversation[];
        workspaces?: Workspace[];
        activeConversationId?: string | null;
        activeWorkspaceId?: string | null;
        layoutVersion?: number;
        layoutViewportWidth?: number;
        leftWidth?: number;
        rightWidth?: number;
        leftCollapsed?: boolean;
        scanResult?: ScanPayload | null;
        results?: ResultsPayload | null;
        resultsSessionId?: string | null;
        resultsHistory?: ResultsSnapshot[];
        activeResultsSnapshotId?: string | null;
        manualResultsSnapshotId?: string | null;
        selectedArtifact?: Artifact | null;
        dismissedArtifactPaths?: string[];
        resultsOpen?: boolean;
        rightPanelMode?: "results" | "plan";
        sourcesOpen?: boolean;
      };
      const savedTrashedConversations = Array.isArray(parsed.trashedConversations)
        ? parsed.trashedConversations
            .filter((conversation) => conversation && typeof conversation.id === "string")
        : [];
      savedTrashedConversations.forEach((conversation) => deletedConversationIdsRef.current.add(conversation.id));
      const trashedIds = new Set(savedTrashedConversations.map((conversation) => conversation.id));
      const savedConversations = (Array.isArray(parsed.conversations) ? parsed.conversations : [])
        .filter((conversation) => conversation && typeof conversation.id === "string" && !trashedIds.has(conversation.id));
      const referencedWorkspaceIds = new Set(
        savedConversations.map((conversation) => normalizedPath(conversation.workspaceId)).filter(Boolean)
      );
      const savedWorkspaces = Array.isArray(parsed.workspaces)
        ? parsed.workspaces.filter(
            (workspace) =>
              referencedWorkspaceIds.has(normalizedPath(workspace.id)) ||
              referencedWorkspaceIds.has(normalizedPath(workspace.path))
          )
        : [];
      // Older linked-task deletion could remove a shared workspace entry while
      // leaving its parent conversations intact. Recover the sidebar grouping
      // from active conversations; no dataset is modified or silently attached.
      for (const conversation of savedConversations) {
        const path = conversation.workspaceId;
        if (path && !savedWorkspaces.some(workspace => normalizedPath(workspace.id) === normalizedPath(path))) {
          savedWorkspaces.push({ id: path, path, name: workspaceName(path) });
        }
      }
      const activeConversation =
        savedConversations.find((conversation) => conversation.id === parsed.activeConversationId) ||
        savedConversations[0] ||
        null;
      const restoredWorkspaceId = activeConversation
        ? activeConversation.workspaceId || null
        : null;
      const shouldRestoreRunState = Boolean(activeConversation && restoredWorkspaceId);
      const conversationRunState = shouldRestoreRunState ? activeConversation?.runState || null : null;

      setConversations(savedConversations);
      setTrashedConversations(savedTrashedConversations);
      setWorkspaces(savedWorkspaces);
      // Plain chats have no workspace-restoration effect to set this ref.
      // Restore identity before progress/reconnection callbacks can arrive.
      conversationIdentityRef.current = activeConversation?.id || null;
      setActiveConversationId(activeConversation?.id || null);
      requestConversationBottom();
      setMessages(activeConversation?.messages || []);
      window.setTimeout(requestConversationBottom, 0);
      window.setTimeout(scheduleConversationBottomSettle, 120);
      setActiveWorkspaceId(restoredWorkspaceId);
      const restoredScan =
        shouldRestoreRunState && (conversationRunState?.scanResult?.plan || conversationRunState?.scanResult?.profile)
          ? conversationRunState.scanResult
          : null;
      const restoredPlanLines = restoredScan?.plan?.lines || restoredScan?.plan_lines || [];
      const restoredResultsPayload = shouldRestoreRunState ? conversationRunState?.results || null : null;
      const restoredResults = shouldRestoreRunState && restoredResultsPayload ? sanitizeResultsPayload(restoredResultsPayload) : null;
      const restoredHistoryPayload = shouldRestoreRunState ? conversationRunState?.resultsHistory || [] : [];
      const restoredHistory = shouldRestoreRunState && Array.isArray(restoredHistoryPayload)
        ? restoredHistoryPayload
            .map((snapshot) => sanitizeResultsSnapshot(snapshot))
            .map((snapshot): ResultsSnapshot | null => (snapshot ? { ...snapshot, sessionId: null } : null))
            .filter((snapshot): snapshot is ResultsSnapshot => Boolean(snapshot))
        : [];
      const restoredSelected =
        (restoredResults ? pickPrimaryReportArtifact(restoredResults.artifacts) : null) ||
        restoredResults?.artifacts.find((artifact) => artifact.path === conversationRunState?.selectedArtifact?.path) ||
        (restoredResults ? pickDefaultArtifact(restoredResults.artifacts) : null);
      const restoredActiveId = restoredHistory.some((snapshot) => snapshot.id === conversationRunState?.activeResultsSnapshotId)
        ? conversationRunState?.activeResultsSnapshotId || null
        : restoredHistory[0]?.id || null;
      const requestedActiveSnapshotId = conversationRunState?.activeResultsSnapshotId || null;
      const requestedManualSnapshotId = conversationRunState?.manualResultsSnapshotId || null;
      const effectiveActiveId = restoredHistory.some((snapshot) => snapshot.id === requestedActiveSnapshotId)
        ? requestedActiveSnapshotId
        : restoredActiveId;
      const restoredManualId = restoredHistory.some((snapshot) => snapshot.id === requestedManualSnapshotId)
        ? requestedManualSnapshotId || null
        : null;

      selectedArtifactPathRef.current = restoredSelected?.path || null;
      setScanResult(sanitizeScanPayload(restoredScan));
      setPlanSnapshot(conversationRunState?.planSnapshot || createPlanSnapshot(restoredScan?.plan || null, restoredPlanLines));
      setResults(restoredResults && restoredResults.artifacts.length ? restoredResults : null);
      setResultsSessionId(null);
      setResultsHistory(restoredHistory);
      setActiveResultsSnapshotId(effectiveActiveId);
      setManualResultsSnapshotId(restoredManualId);
      setDismissedArtifactPaths(
        shouldRestoreRunState
          ? conversationRunState?.dismissedArtifactPaths || []
          : []
      );
      setSelectedArtifact(restoredSelected);
      setResultsOpen(Boolean(conversationRunState?.resultsOpen));
      setRightPanelMode(conversationRunState?.rightPanelMode === "plan" ? "plan" : "results");
      if (typeof parsed.sourcesOpen === "boolean") setSourcesOpen(parsed.sourcesOpen);
    } catch {
      window.localStorage.removeItem(UI_STATE_KEY);
    }
  }, []);

  const conversationStatusKey = conversations.map(item => item.id).sort().join("\n");
  const conversationCacheRef = useRef(conversations);
  conversationCacheRef.current = conversations;
  useEffect(() => {
    if (!conversationStatusKey) return;
    let cancelled = false;
    const reconcile = async () => {
      try {
        const response = await api("/api/conversations/status", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ids: conversationStatusKey.split("\n") }),
        });
        if (!response.ok) throw new Error(await response.text());
        const payload = await response.json() as { conversations: Array<{ id: string; status: string }> };
        if (cancelled) return;
        const removedIds = new Set(payload.conversations
          .filter(item => item.status === "trashed" || item.status === "deleted").map(item => item.id));
        if (!removedIds.size) return;
        removedIds.forEach(id => deletedConversationIdsRef.current.add(id));
        const removed = conversationCacheRef.current.filter(item => removedIds.has(item.id));
        const remaining = conversationCacheRef.current.filter(item => !removedIds.has(item.id));
        trashConversationRecords(removed.filter(item => payload.conversations.some(record => record.id === item.id && record.status === "trashed")));
        setConversations(remaining);
        const unusedPaths = removed.map(item => item.workspaceId)
          .filter(path => !remaining.some(item => item.workspaceId === path));
        forgetWorkspacePaths(unusedPaths);
        removePersistedConversationState([...removedIds], unusedPaths);
        if (activeConversationId && removedIds.has(activeConversationId)) {
          applyActiveConversationAfterRemoval(remaining);
        }
      } catch (error) {
        if (!cancelled) setError(prettyError(error));
      }
    };
    void reconcile();
    window.addEventListener("focus", reconcile);
    return () => { cancelled = true; window.removeEventListener("focus", reconcile); };
  }, [conversationStatusKey, activeConversationId]);

  useEffect(() => {
    if (!restoredRef.current || sessionId || !activeWorkspaceId) return;
    // A pending session for the previous task must not block this task's
    // restoration. createSession deduplicates requests for the same identity
    // and discards late responses after the user switches conversations.
    if (sessionCreationRef.current?.id === activeConversationId) return;
    conversationIdentityRef.current = activeConversationId;
    // A reconnect may clear an expired pending receipt without changing the
    // saved workspace. Resume source restoration when that reconnect finishes.
    if (activeTurnStarting) return;
    if (activeConversationId && readPendingTurn(activeConversationId)) return;
    if (restoredWorkspaceSessionRef.current === activeWorkspaceId) return;
    const workspace = workspaces.find((item) => item.id === activeWorkspaceId);
    const workspacePath = workspace?.path || activeWorkspaceId;
    if (!workspacePath) return;
    restoredWorkspaceSessionRef.current = activeWorkspaceId;
    setRestoringWorkspacePath(workspacePath);
    const savedPaths = conversations.find(item => item.id === activeConversationId)?.runState?.sourcePaths;
    void (async () => {
      const created = await createSession({ preserveRunState: true, conversationId: activeConversationId || undefined });
      if (!created || conversationIdentityRef.current !== activeConversationId) return;
      // Linked sessions already restore their individual sources server-side.
      // Their common workspace directory is only a grouping, not another input.
      const linkedPaths = created.data_sources?.map(source => source.path) || [];
      const paths = savedPaths?.length ? savedPaths : linkedPaths.length ? linkedPaths : [workspacePath];
      let restoredSessionId: string | undefined = created.session_id;
      for (const path of paths) {
        if (conversationIdentityRef.current !== activeConversationId) return;
        const payload = await addSourcePath(path, restoredSessionId, { preserveRunState: true, conversationId: activeConversationId });
        if (!payload) return;
        restoredSessionId = payload.session.session_id;
      }
      if (restoredSessionId && conversationIdentityRef.current === activeConversationId) void loadResults(restoredSessionId);
    })().finally(() => {
      setRestoringWorkspacePath((current) => (current === workspacePath ? null : current));
    });
  }, [activeConversationId, activeWorkspaceId, activeTurnStarting, sessionId, workspaces]);

  useEffect(() => {
    currentJobIdRef.current = runIsActive ? jobId : null;
    if (!runIsActive) currentJobConfirmedRef.current = false;
  }, [jobId, runIsActive]);

  useEffect(() => {
    if (!jobId || !jobStatus || jobStatus === "queued" || jobStatus === "running" || jobStatus === "cancelling") return;
    currentJobIdRef.current = null;
    setRunCancelRequested(false);
    setRunForceStopAvailable(false);
    clearForceStopTimer();
  }, [jobId, jobStatus]);

  useEffect(() => {
    return () => clearForceStopTimer();
  }, []);

  useEffect(() => {
    // Wait for the saved conversations to commit before writing the first snapshot.
    if (!uiStateHydrated) return;
    const trashedIds = new Set([
      ...trashedConversations.map((conversation) => conversation.id),
      ...Array.from(deletedConversationIdsRef.current),
    ]);
    const liveConversations = conversations.filter((conversation) => !trashedIds.has(conversation.id));
    const referencedWorkspaceIds = new Set(
      liveConversations.map((conversation) => normalizedPath(conversation.workspaceId)).filter(Boolean)
    );
    const persistedWorkspaces = workspaces.filter(
      (workspace) =>
        referencedWorkspaceIds.has(normalizedPath(workspace.id)) ||
        referencedWorkspaceIds.has(normalizedPath(workspace.path))
    );
    const persistedActiveWorkspaceId =
      activeWorkspaceId && referencedWorkspaceIds.has(normalizedPath(activeWorkspaceId)) ? activeWorkspaceId : null;
    const activeConversation = liveConversations.find((conversation) => conversation.id === activeConversationId) || null;
    const activeConversationWorkspaceId =
      activeConversation?.workspaceId && referencedWorkspaceIds.has(normalizedPath(activeConversation.workspaceId))
        ? activeConversation.workspaceId
        : null;
    const shouldPersistRunState = Boolean(
      activeConversationWorkspaceId &&
      persistedActiveWorkspaceId &&
      normalizedPath(activeConversationWorkspaceId) === normalizedPath(persistedActiveWorkspaceId)
    );
    const activeRunState = shouldPersistRunState
      ? (session?.active_path ? captureCurrentRunState() : activeConversation?.runState || null)
      : null;
    const conversationsToPersist = liveConversations.map((conversation) =>
      conversation.id === activeConversationId ? { ...conversation, runState: activeRunState } : conversation
    );
    const persistedActiveConversationId = activeConversation ? activeConversationId : liveConversations[0]?.id || null;
    const payload = {
      installationId: getInstallationId(),
      layoutVersion: UI_LAYOUT_VERSION,
      layoutViewportWidth: window.innerWidth,
      conversations: conversationsToPersist,
      trashedConversations,
      workspaces: persistedWorkspaces,
      activeConversationId: persistedActiveConversationId,
      activeWorkspaceId: persistedActiveWorkspaceId,
      leftWidth,
      leftCollapsed,
      rightWidth,
      scanResult: null,
      results: null,
      resultsSessionId: null,
      resultsHistory: [],
      activeResultsSnapshotId: null,
      manualResultsSnapshotId: null,
      dismissedArtifactPaths: [],
      selectedArtifact: null,
      resultsOpen,
      rightPanelMode,
      sourcesOpen,
    };
    window.localStorage.setItem(UI_STATE_KEY, JSON.stringify(payload));
  }, [uiStateHydrated, activeConversationId, activeResultsSnapshotId, activeWorkspaceId, conversations, dismissedArtifactPaths, leftCollapsed, leftWidth, manualResultsSnapshotId, planSnapshot, results, resultsHistory, resultsOpen, resultsSessionId, rightPanelMode, rightWidth, scanResult, selectedArtifact, sourcesOpen, trashedConversations, workspaces]);

  useEffect(() => {
    const messageCountGrew = messages.length > previousMessageCountRef.current;
    previousMessageCountRef.current = messages.length;
    const lastMessage = messages[messages.length - 1];
    if (messageCountGrew && (lastMessage?.role === "user" || interactionLocked || forceScrollToBottomRef.current)) {
      shouldStickToBottomRef.current = true;
      forceScrollToBottomRef.current = true;
      setShowJumpToBottom(false);
    }
    const frame = window.requestAnimationFrame(() => {
      if (forceScrollToBottomRef.current || shouldStickToBottomRef.current) {
        scrollConversationToBottom("auto");
        window.requestAnimationFrame(() => scrollConversationToBottom("auto"));
      } else {
        setShowJumpToBottom(true);
      }
    });
    const settleTimer = window.setTimeout(() => {
      if (forceScrollToBottomRef.current || shouldStickToBottomRef.current) scrollConversationToBottom("auto");
    }, 120);
    const lateSettleTimer = window.setTimeout(() => {
      if (forceScrollToBottomRef.current || shouldStickToBottomRef.current) {
        scrollConversationToBottom("auto");
        forceScrollToBottomRef.current = false;
      }
    }, 700);
    return () => {
      window.cancelAnimationFrame(frame);
      window.clearTimeout(settleTimer);
      window.clearTimeout(lateSettleTimer);
    };
  }, [messages, interactionLocked, executionBrief, events.length, editingIndex]);

  useEffect(() => {
    const scroller = conversationScrollRef.current;
    if (!scroller) return undefined;
    const maybeStickToBottom = () => {
      if (!forceScrollToBottomRef.current && !shouldStickToBottomRef.current) return;
      scheduleConversationBottomSettle();
    };
    const mutationObserver = new MutationObserver(maybeStickToBottom);
    mutationObserver.observe(scroller, { childList: true, subtree: true, characterData: true });
    const resizeObserver =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(maybeStickToBottom);
    resizeObserver?.observe(scroller);
    maybeStickToBottom();
    return () => {
      mutationObserver.disconnect();
      resizeObserver?.disconnect();
    };
  }, [activeConversationId]);

  useEffect(() => {
    if (!jobId) return undefined;
    const es = new EventSource(`/api/jobs/${jobId}/events`);
    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data) as JobEvent;
        if (data.kind === "job_heartbeat") {
          setJobHeartbeatMessage(String(data.message || "Still working through the current plan."));
          if (typeof data.status === "string") setJobStatus(data.status as JobStatus);
          return;
        }
        setEvents((prev) => appendLiveRunEvent(prev, data));
        if (data.kind === "job_status" && typeof data.status === "string") {
          const status = data.status as JobStatus;
          setJobStatus(status);
          if (status === "cancelling") setRunCancelRequested(true);
          if (status === "force_stopping") {
            setRunCancelRequested(true);
            setRunForceStopAvailable(false);
          }
        }
        if (data.kind === "force_stop_requested") {
          setRunCancelRequested(true);
          setRunForceStopAvailable(false);
        }
        if ((data.kind === "autopilot_finished" || data.kind === "joint_autopilot_finished" || data.kind === "task_run_finished") && !runSummaryAppendedRef.current) {
          runSummaryAppendedRef.current = true;
          appendAgentMessage("Run summary", formatRunExecutionBrief(data));
        }
        if (data.kind === "done") {
          es.close();
          void (async () => {
            let finishedEvent: JobEvent | null = null;
            try {
              const r = await api(`/api/jobs/${jobId}`);
              if (r.ok) finishedEvent = jobResultToFinishedEvent((await r.json()) as JobSummaryPayload);
            } catch {
              finishedEvent = null;
            }
            await completeCurrentJobFromEvent(data, finishedEvent, { appendEvents: Boolean(finishedEvent), jobId, targetSessionId: sessionId });
          })();
        }
      } catch {
        setEvents((prev) => appendLiveRunEvent(prev, { kind: "message", message: ev.data }));
      }
    };
    es.onerror = () => es.close();
    return () => es.close();
  }, [jobId]);

  useEffect(() => {
    if (!jobId || (jobStatus !== "running" && jobStatus !== "queued" && jobStatus !== "cancelling" && jobStatus !== "force_stopping")) return undefined;
    const t = window.setInterval(async () => {
      const r = await api(`/api/jobs/${jobId}`);
      if (r.ok) {
        const j = (await r.json()) as JobSummaryPayload;
        currentJobConfirmedRef.current = true;
        setJobStatus(j.status);
        if (!isActiveJobStatus(j.status)) {
          const finishedEvent = jobResultToFinishedEvent(j);
          await completeCurrentJobFromEvent(
            { kind: "done", job_status: j.status },
            finishedEvent,
            { appendEvents: true, jobId, targetSessionId: sessionId }
          );
        }
      } else if (r.status === 404) {
        clearStaleJobState();
      }
    }, 1500);
    return () => window.clearInterval(t);
  }, [jobId, jobStatus]);

  const renderConversationButton = (conversation: Conversation) => (
    <div
      key={conversation.id}
      className={conversation.id === activeConversationId ? "conversation-row active" : "conversation-row"}
    >
      {selectingTasks && <input type="checkbox" className="task-link-checkbox"
        aria-label={t("Select {0}",{0:conversation.title})}
        checked={selectedTaskIds.includes(conversation.id)}
        disabled={linkingTasks || runningConversationIds.has(conversation.id)}
        title={t(runningConversationIds.has(conversation.id) ? "Wait for this task to finish before linking" : "Select task to link")}
        onChange={event=>setSelectedTaskIds(ids=>event.target.checked ? [...ids,conversation.id] : ids.filter(id=>id!==conversation.id))} />}
      <button type="button" className="conversation-main" onClick={() => {
        if(selectingTasks) {
          if(!linkingTasks && !runningConversationIds.has(conversation.id)) setSelectedTaskIds(ids=>ids.includes(conversation.id) ? ids.filter(id=>id!==conversation.id) : [...ids,conversation.id]);
        } else setActiveConversation(conversation);
      }}>
        <span>
          <strong>{conversation.title === "New chat" && !conversation.messages.some(message => message.role === "user") ? t("New chat") : conversation.title}</strong>
          <small>{conversation.linkedSources ? t("{0} linked tasks",{0:conversation.linkedSources.length}) : conversation.workspaceId ? workspaceName(conversation.workspaceId) : t("Chat")}</small>
        </span>
      </button>
      {(runningConversationIds.has(conversation.id) || unreadConversationIds.includes(conversation.id)) && (
        <span className="task-running-indicator" role="status"
          aria-label={t(runningConversationIds.has(conversation.id) ? "Task running" : "Task finished · unread")}
          title={t(runningConversationIds.has(conversation.id) ? "Task running" : "Task finished · unread")}>
          <span className={runningConversationIds.has(conversation.id) ? "task-running-spinner" : "task-unread-dot"} aria-hidden="true" />
        </span>
      )}
      {!selectingTasks && <span className="conversation-actions" aria-hidden={false}>
        <button
          type="button"
          aria-label={t("Bind dataset for {0}", { 0: conversation.title })}
          onClick={() => {
            setDatasetBindConversationId(conversation.id);
            setDatasetPathDraft(conversation.workspaceId || "");
            setDatasetBindOpen(true);
          }}
        >
          +
        </button>
        <button
          type="button"
          aria-label={t("Delete {0}", { 0: conversation.title })}
          onClick={() => {
            void deleteConversation(conversation.id);
          }}
        >
          ✕
        </button>
      </span>}
    </div>
  );

  return (
    <main className={`app-shell${effectiveLeftCollapsed ? " left-collapsed" : ""}${skillPreviewOpen ? " skill-preview-open" : ""}`} style={shellStyle}>
      <div className="workspace-atmosphere" aria-hidden="true" />

      {dropletReview && dropletReview.conversationId === activeConversationId && <DropletReview sessionId={dropletReview.sessionId} artifactId={dropletReview.artifactId} onClose={() => setDropletReview(null)} onSaved={refreshDropletReviewResults} />}

      {folderPicker && <FolderPicker onClose={() => setFolderPicker(null)} onChoose={path => {
        const mode = folderPicker;
        setFolderPicker(null);
        if (mode === "chat") void startChatWithDataset(path);
        else if (mode === "source") void addSourcePath(path);
        else void bindDatasetToConversation(path);
      }} />}

      {newChatOpen && (
        <WorkbenchDialog titleId="new-chat-title" onDismiss={() => setNewChatOpen(false)}>
          <section className="new-chat-modal">
            <button type="button" className="modal-close" aria-label={t("Close new chat dialog")} onClick={() => setNewChatOpen(false)}>
              ✕
            </button>
            <p>{t("Start")}</p>
            <h2 id="new-chat-title">{t("New chat")}</h2>
            <span>{t("Attach data now, or start with a plain chat.")}</span>
            <div className="modal-actions">
              <button type="button" className="modal-primary" onClick={() => void chooseDatasetFolder()} disabled={busy === "choose-directory"}>
                {busy === "choose-directory" ? t("Opening...") : t("Choose folder")}
              </button>
              <button type="button" className="modal-secondary" onClick={startChatWithoutDataset}>{t("Later ")}</button>
            </div>
            <form
              className="path-paste"
              onSubmit={(event) => {
                event.preventDefault();
                void startChatWithDataset(manualDatasetPath);
              }}
            >
              <input
                value={manualDatasetPath}
                onChange={(event) => setManualDatasetPath(event.target.value)}
                placeholder={t("paste dataset path")}
                aria-label={t("Dataset path")}
              />
              <button type="submit" aria-label={t("Use pasted dataset path")} disabled={!manualDatasetPath.trim()}>
                ↑
              </button>
            </form>
          </section>
        </WorkbenchDialog>
      )}

      {localModelsOpen && <LocalModels api={api} onClose={() => setLocalModelsOpen(false)} onChange={loadLlmConfig} onCatalogChange={setLocalCatalog} onSelect={async model => {
        const selected = await selectLlmChoice({ provider:"local", label:model.display_name, model:model.id, resolved_model:model.display_name }, true);
        if (selected) setLocalModelsOpen(false);
        else throw new Error(t("Local request failed."));
      }} />}
      {llmOpen && (
        <WorkbenchDialog titleId="llm-title" onDismiss={() => { if (busy !== "llm") closeLlmKeyManager(); }} returnFocus={modelMenuTriggerRef}>
          <section className="new-chat-modal llm-modal">
            <button type="button" className="modal-close" aria-label={t("Close LLM dialog")} onClick={closeLlmKeyManager} disabled={busy === "llm"}>✕</button>
            <p>{t("Settings")}</p>
            <h2 id="llm-title">{t("Manage API keys")}</h2>
            <span>{t("Name your keys and choose one default for each provider.")}</span>
            {!llmManageMode && <span className="llm-key-pending">{t("Add or select a default key to use {0}.", { 0: llmChoiceName(selectedLlm) })}</span>}
            <label className="llm-key-provider">
              <span>{t("API provider")}</span>
              <span className="llm-key-provider-control">
                <select aria-label={t("API provider")} value={selectedLlm.provider} disabled={busy === "llm"} onChange={(event) => {
                  const provider = event.target.value;
                  const savedModel = savedLlmEntry(provider)?.model;
                  setSelectedLlm(llmChoices.find((choice) => choice.provider === provider && choice.model === savedModel)
                    || (provider === "gemini" ? DEFAULT_GEMINI_LLM : DEFAULT_LLM));
                  setLlmManageMode(true);
                  resetLlmKeyForm(!savedLlmEntry(provider)?.api_keys?.length);
                }}>
                  <option value="openai">OpenAI</option>
                  <option value="gemini">Gemini</option>
                </select>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m8 10 4 4 4-4" /></svg>
              </span>
            </label>
            <div className="llm-key-list" aria-label={t("Saved LLM keys")}>
              {(savedLlmEntry(selectedLlm.provider)?.api_keys || []).map((key) => (
                <div className="llm-key-row" key={key.id}>
                  <label className="llm-key-default">
                    <input type="radio" name="default-api-key" checked={key.is_default} onChange={() => void setDefaultLlmKey(key)} disabled={busy === "llm"} aria-label={t("Use {0} as default", { 0: key.name })} />
                    <span className="llm-key-name" title={key.name}>{key.name}</span>
                    {key.is_default && <small>{t("Default")}</small>}
                  </label>
                  <div className="llm-key-row-actions">
                    <button type="button" aria-label={t("Edit {0}", { 0: key.name })} onClick={() => editLlmKey(key)} disabled={busy === "llm"}>{t("Edit")}</button>
                    <button type="button" className="llm-key-delete" aria-label={t("Delete {0}", { 0: key.name })} onClick={() => void deleteLlmKey(key)} disabled={busy === "llm"}>{t("Delete ")}</button>
                  </div>
                </div>
              ))}
              {!savedLlmEntry(selectedLlm.provider)?.api_keys?.length && <p className="llm-key-empty">{t("No saved keys for this provider.")}</p>}
            </div>
            {savedLlmEntry(selectedLlm.provider)?.environment_key_configured && !savedLlmEntry(selectedLlm.provider)?.api_keys?.length && <p className="llm-key-hint">{t("An environment key is available. Save a named key to manage it here.")}</p>}
            {Boolean(savedLlmEntry(selectedLlm.provider)?.api_keys?.length) && !savedLlmEntry(selectedLlm.provider)?.api_key_configured && <p className="llm-key-hint" role="status">{t("Select a default key to use this provider.")}</p>}
            {llmKeyFormOpen ? (
              <form className="llm-key-form" onSubmit={(event) => { event.preventDefault(); void saveLlmKey(); }}>
                <strong>{llmKeyEditId ? t("Edit API key") : t("Add API key")}</strong>
                <label>
                  <span>{t("Key name")}</span>
                  <input ref={llmKeyNameRef} value={llmKeyNameDraft} onChange={(event) => setLlmKeyNameDraft(event.target.value)} placeholder={t("e.g. Research project")} aria-label={t("API key name")} autoComplete="off" maxLength={64} disabled={busy === "llm"} />
                </label>
                <label>
                  <span>{t("API key")}</span>
                  <input value={llmKeyDraft} onChange={(event) => setLlmKeyDraft(event.target.value)} placeholder={llmKeyEditId ? t("Leave blank to keep the current key") : t("Paste your API key")} aria-label={t("LLM API token")} type="password" autoComplete="off" disabled={busy === "llm"} />
                </label>
                {llmKeyEditId && <p>{t("Change the name, or paste a new key to replace it.")}</p>}
                <div className="llm-key-form-actions">
                  <button type="submit" className="modal-primary" disabled={busy === "llm"}>{t("Save key")}</button>
                  <button type="button" className="modal-secondary" onClick={() => resetLlmKeyForm()} disabled={busy === "llm"}>{t("Cancel ")}</button>
                </div>
              </form>
            ) : <button type="button" className="llm-key-add" onClick={() => resetLlmKeyForm(true)} disabled={busy === "llm"}>{t("Add API key")}</button>}
            {llmKeyError && <p className="llm-key-error" role="alert">{llmKeyError}</p>}
            <details className="llm-key-disclosure">
              <summary>{t("Storage, billing and data use")}</summary>
              <p>{t("Keys are stored locally with owner-only access, separately for each provider. No automatic provider switching.")}</p>
              {selectedLlm.provider === "gemini" ? <p>{t("Gemini pricing, quotas and model access depend on your Google project. Carbon, Neon, Argon and Pro Preview require paid API access. Unpaid inputs and outputs may improve Google products; data-use and regional terms apply. No automatic model or provider switching.")}{" "}<a href="https://aistudio.google.com/api-keys" target="_blank" rel="noreferrer">Google AI Studio</a>{" · "}<a href="https://ai.google.dev/gemini-api/terms" target="_blank" rel="noreferrer">{t("Terms")}</a></p> : <p>{t("One OpenAI key works across GPT models. Higher model tiers can increase cost.")}</p>}
            </details>
            <div className="llm-key-footer">
              {!llmManageMode && savedLlmEntry(selectedLlm.provider)?.api_key_configured && <button type="button" className="modal-primary" onClick={() => { if (llmConfig) void finishPendingLlmSelection(llmConfig); }} disabled={busy === "llm"}>{t("Use model")}</button>}
              <button type="button" className="modal-secondary" onClick={closeLlmKeyManager} disabled={busy === "llm"}>{t("Done")}</button>
            </div>
          </section>
        </WorkbenchDialog>
      )}

      {datasetBindOpen && (
        <WorkbenchDialog titleId="dataset-bind-title" onDismiss={() => setDatasetBindOpen(false)}>
          <section className="new-chat-modal">
            <button
              type="button"
              className="modal-close"
              aria-label={t("Close dataset dialog")}
              onClick={() => {
                setDatasetBindOpen(false);
                setDatasetBindConversationId(null);
                setDatasetPathDraft("");
              }}
            >
              ✕
            </button>
            <p>{t("Dataset")}</p>
            <h2 id="dataset-bind-title">{t("Set data path")}</h2>
            <span>{t("Attach a dataset to this chat, or replace the current one.")}</span>
            <div className="modal-actions">
              <button type="button" className="modal-primary" onClick={() => void chooseDatasetForConversation()} disabled={busy === "choose-directory"}>
                {busy === "choose-directory" ? t("Opening...") : t("Choose folder")}
              </button>
              <button
                type="button"
                className="modal-secondary"
                onClick={() => {
                  setDatasetBindOpen(false);
                  setDatasetBindConversationId(null);
                  setDatasetPathDraft("");
                }}
              >{t("Cancel ")}</button>
            </div>
            <form
              className="path-paste"
              onSubmit={(event) => {
                event.preventDefault();
                void bindDatasetToConversation(datasetPathDraft);
              }}
            >
              <input
                value={datasetPathDraft}
                onChange={(event) => setDatasetPathDraft(event.target.value)}
                placeholder={t("paste dataset path")}
                aria-label={t("Dataset path for this chat")}
              />
              <button type="submit" aria-label={t("Use pasted dataset path")} disabled={!datasetPathDraft.trim()}>
                ↑
              </button>
            </form>
          </section>
        </WorkbenchDialog>
      )}

      <div className={effectiveLeftCollapsed ? "left-stack collapsed" : "left-stack"}>
        <aside className={effectiveLeftCollapsed ? "task-rail collapsed" : "task-rail"}>
          <div className="rail-main">
          <div className="brand-lockup">
            <div className="brand-identity">
              <button
                type="button"
                className="brand-mark brand-collapse-button"
                aria-label={effectiveLeftCollapsed ? t("Expand workspace panel") : t("Collapse workspace panel")}
                data-testid="workspace-rail-brand-toggle"
                onClick={toggleLeftRail}
              >
                <span className="brand-initials"><LiquidAgentMark className="brand-logo" /></span>
                <span className="panel-icon" aria-hidden="true" />
              </button>
              <div className="brand-copy">
                <h1>LIQUID-Agent</h1>
                <span>{modelStatusLabel}</span>
                <button type="button" className="portal-return-button" onClick={openPortalHome}>{t("Portal home ")}</button>
              </div>
            </div>
            <div className="workspace-appearance-actions"><LanguagePicker /><ThemePicker /></div>
          </div>

          <div className="new-chat-row">
          <button type="button" className="new-chat-button" onClick={startNewConversation} disabled={linkingTasks}>
            <span>{effectiveLeftCollapsed ? "+" : t("New chat")}</span>
          </button>
          <div className="task-link-controls">
            {selectingTasks && <small aria-live="polite">{selectedTaskIds.length}</small>}
            <button type="button" className="task-link-button" disabled={linkingTasks}
              aria-label={t(selectedTaskIds.length>=2 ? "Link selected tasks" : "Select tasks")}
              title={t(selectedTaskIds.length>=2 ? "Link selected tasks" : "Select at least two tasks")}
              onClick={()=>selectedTaskIds.length>=2 ? void linkSelectedTasks() : setSelectingTasks(true)}>
              {selectedTaskIds.length>=2 ? <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"><path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2"/></svg> : t("Select")}
            </button>
            {selectingTasks && <button type="button" className="task-link-button task-link-cancel" aria-label={t("Cancel task selection")} disabled={linkingTasks}
              onClick={()=>{setSelectingTasks(false);setSelectedTaskIds([]);}}>×</button>}
          </div>
          </div>
          {selectingTasks && <small className="task-link-hint">{t("Select at least two tasks")}</small>}
          <section className="trash-drawer">
            <button type="button" className="trash-toggle" aria-label={t("Trash")} aria-expanded={trashOpen}
              onClick={toggleTrashDrawer}>
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 10v7M14 10v7" /></svg>
              <span>{t("Trash")}</span>
              <small>{trashedConversations.length || ""}</small>
              <svg className="trash-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m8 10 4 4 4-4" /></svg>
            </button>
            {trashOpen && <div className="trash-body" role="region" aria-label={t("Conversation Trash")}>
              {trashedConversations.length === 0 && <p>{t("Trash is empty.")}</p>}
              {trashedConversations.map(conversation => (
                <article key={conversation.id} className="trash-item">
                  <strong title={conversation.title}>{conversation.title}</strong>
                  <div className="trash-item-actions">
                    <button type="button" disabled={Boolean(busy) || conversation.purgeStarted} onClick={() => void restoreTrashedConversation(conversation)}>{t("Restore")}</button>
                    <button type="button" disabled={Boolean(busy)} onClick={() => void purgeTrashedConversation(conversation)}>{t("Delete permanently")}</button>
                  </div>
                </article>
              ))}
            </div>}
          </section>

          <section className="conversation-list" aria-label={t("Conversations")}>
            {unscopedConversations.map(renderConversationButton)}
            {workspaces.map((workspace) => {
              const grouped = conversations.filter((conversation) => conversation.workspaceId === workspace.id);
              if (grouped.length === 0) return null;
              return (
                <div key={workspace.id} className="workspace-group">
                  <button
                    type="button"
                    className={workspace.id === activeWorkspaceId ? "workspace-title active" : "workspace-title"}
                    onClick={() => void selectWorkspace(workspace)}
                  >
                    <strong>{workspace.name}</strong>
                    <small className="scrollable-path" title={workspace.path}>{workspace.path}</small>
                  </button>
                  <div className="workspace-conversations">{grouped.map(renderConversationButton)}</div>
                </div>
              );
            })}
            {conversations.length === 0 && (
              <p className="rail-hint">{t("Start a chat. You can attach data now or later.")}</p>
            )}
          </section>
          </div>

        </aside>

        <section className={isJointSession ? "source-drawer rail-source-drawer joint" : "source-drawer rail-source-drawer"}>
          <button type="button" className="drawer-head" onClick={() => setSourcesOpen((value) => !value)} aria-expanded={sourcesOpen}>
            <span>
              <strong>{t("Sources")}</strong>
              <small className="source-status">{isRestoringWorkspace && displayDataSources.length === 0 ? t("Reconnecting") : displaySourceLabel}</small>
            </span>
            <b className="drawer-toggle-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" focusable="false">
                <path d="M7.2 9.4 12 14.2l4.8-4.8" />
              </svg>
            </b>
          </button>

          <div className={sourcesOpen ? "drawer-body source-body open" : "drawer-body source-body"} aria-hidden={!sourcesOpen}>
            <div className="source-body-inner">
              <div className="source-list">
                {displayDataSources.map((source, index) => (
                  <article key={source.source_id} className={`source-card${sourceIsRunning(source) ? " source-in-use" : ""}`}
                    aria-label={sourceIsRunning(source) ? t("{0}: attached to a running task", { 0: source.name }) : source.name}
                    title={sourceIsRunning(source) ? t("Attached to a running task") : undefined}>
                    <div>
                      <span>{index + 1}</span>
                      <strong>{source.name}</strong>
                      <button type="button" className="source-remove" aria-label={t("Remove {0}", { 0: source.name })} onClick={() => void removeDisplaySource(source)} disabled={interactionLocked || busy === "remove-source"}>
                        ✕
                      </button>
                    </div>
                    {source.display_group && source.children?.length ? (
                      <small>{uiCount(source.children.length, "{count} internal analyzable area detected", "{count} internal analyzable areas detected")}</small>
                    ) : null}
                    <p className="scrollable-path" title={source.path}>{source.path}</p>
                  </article>
                ))}
                {displayDataSources.length === 0 && (
                  <div className="empty-state compact">
                    {isRestoringWorkspace ? t("Reconnecting {0}...", { 0: compactPath(restoringWorkspacePath) }) : t("No sources yet. Paste a folder path, press Enter, or choose a folder.")}
                  </div>
                )}
              </div>

              {(metadataProfile || session?.metadata_ignored) && (
                <section className="metadata-card" aria-label={t("Metadata decision")}>
                  <div className="metadata-card-head">
                    <span>
                      <strong>{t("Metadata")}</strong>
                      <small>{t(metadataModeLabel(session?.metadata_ignored ? "ignored" : metadataProfile?.supervision_mode))}</small>
                    </span>
                    {metadataProfile?.label_col && <span className="metadata-confidence">{metadataPercent(metadataProfile?.confidence)}</span>}
                  </div>
                  <div className="metadata-facts">
                    <span>{metadataProfile?.label_col ? t("label · {0}", { 0: metadataProfile.label_col }) : t("no active label")}</span>
                    {metadataProfile?.label_col && <><span>{t("coverage · {0}", { 0: metadataPercent(metadataProfile?.coverage) })}</span><span>{t(metadataProfile?.modeling_backend || "backend · none")}</span></>}
                  </div>
                  {metadataClassText && <p className="metadata-class-line">{metadataClassText}</p>}
                  {metadataProfile?.selected_table && (
                    <p className="metadata-table-line" title={metadataProfile.selected_table}>
                      {compactPath(metadataProfile.selected_table)}
                    </p>
                  )}
                  {metadataProfile?.warnings?.[0] && <p className="metadata-warning">{metadataProfile.warnings[0]}</p>}
                  <div className="metadata-actions">
                    <button type="button" onClick={prepareMetadataChange} disabled={interactionLocked || !sessionId || busy === "metadata"}>{t("Change ")}</button>
                    {session?.metadata_ignored ? (
                      <button type="button" onClick={() => void restoreMetadataDetection()} disabled={interactionLocked || !sessionId || busy === "metadata"}>{t("Detect again ")}</button>
                    ) : (
                      <button type="button" onClick={() => void ignoreMetadataSelection()} disabled={interactionLocked || !sessionId || busy === "metadata"}>{t("Ignore ")}</button>
                    )}
                  </div>
                </section>
              )}

              {sourceError && (
                <div
                  key={sourceError}
                  className={sourceErrorHovered ? "source-error paused" : "source-error"}
                  role="alert"
                  onMouseEnter={() => setSourceErrorHovered(true)}
                  onMouseLeave={() => setSourceErrorHovered(false)}
                >
                  {t(sourceError)}
                </div>
              )}

              <form
                className="source-add-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  submitSourcePathDraft();
                }}
              >
                <input
                  ref={sourcePathInputRef}
                  value={sourcePathDraft}
                  onChange={(event) => setSourcePathDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key !== "Enter") return;
                    event.preventDefault();
                    submitSourcePathDraft();
                  }}
                  placeholder={t("add dataset folder path")}
                  aria-label={t("Add data source path")}
                  disabled={interactionLocked || isRestoringWorkspace}
                />
                <button type="button" className="source-folder-button" aria-label={t("Choose source folder")} onClick={() => void chooseSourceFolder()} disabled={interactionLocked || isRestoringWorkspace || busy === "choose-directory" || busy === "add-source" || busy === "scan"}>
                  <svg viewBox="0 0 24 24" focusable="false" aria-hidden="true">
                    <path d="M3.8 7.2h6.1l1.6 2h8.7v7.9a2.1 2.1 0 0 1-2.1 2.1H5.9a2.1 2.1 0 0 1-2.1-2.1V7.2Z" />
                    <path d="M3.8 7.2V5.9a2.1 2.1 0 0 1 2.1-2.1h4.5l1.7 2h6a2.1 2.1 0 0 1 2.1 2.1v1.3" />
                  </svg>
                </button>
                <button
                  type="submit"
                  className="source-inline-submit"
                  aria-label={t("Add pasted source path")}
                  onClick={(event) => {
                    event.preventDefault();
                    submitSourcePathDraft();
                  }}
                  disabled={interactionLocked || isRestoringWorkspace || !sourcePathDraft.trim() || busy === "add-source" || busy === "scan"}
                >
                  +
                </button>
              </form>
            </div>
          </div>
        </section>

        <section className="skill-drawer rail-skill-drawer">
          <button type="button" className="drawer-head subtle" onClick={() => setSkillsOpen((value) => !value)} aria-expanded={skillsOpen}>
            <span>
              <strong>{t("Skills")}</strong>
              <small>{skillLibrary ? t(skillLibrary.user_count === 1 ? "{0} professional skills · {1} personal note" : "{0} professional skills · {1} personal notes", { 0: skillLibrary.default_count, 1: skillLibrary.user_count }) : t("Loading skill library")}</small>
            </span>
            <b className="drawer-toggle-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" focusable="false">
                <path d="M7.2 9.4 12 14.2l4.8-4.8" />
              </svg>
            </b>
          </button>

          <div className={skillsOpen ? "drawer-body skill-body open" : "drawer-body skill-body"} aria-hidden={!skillsOpen}>
            <div className="skill-body-inner">
              <p className="skill-intro" title={t("The agent selects full professional guidance when relevant. Skills do not authorize analysis or add uninstalled tools. Personal notes remain distinct from maintained guidance.")}>{t("Task-specific guidance. Select a skill to read it.")}</p>
              <SkillTree items={skillLibrary?.catalog || []} selected={selectedSkillKey}
                pendingKeys={pendingSkillReviews.map(p => p.key)}
                reviewActions={key => {
                  const proposal = pendingSkillReviews.find(p => p.key === key);
                  return proposal ? <SkillReviewActions review={skillReviews} proposal={proposal} /> : null;
                }}
                onSelect={key => {
                  const proposal = pendingSkillReviews.find(p => p.key === key);
                  if (proposal) skillReviews.setSelected(proposal.id);
                  else void selectProfessionalSkill(key);
                }} />
              <label className="skill-field">
                <span>{t("Save a reusable note")}</span>
                <small className="skill-help">{t("Keep your own method rules or preferences for future tasks. This does not install a tool or change the maintained skills.")}</small>
                <div className="skill-memory-type" role="group" aria-label={t("Skill type")}>
                  <button
                    type="button"
                    className={skillMemoryType === "professional" ? "active" : ""}
                    onClick={() => setSkillMemoryType("professional")}
                    aria-pressed={skillMemoryType === "professional"}
                  >{t("Method rule ")}</button>
                  <button
                    type="button"
                    className={skillMemoryType === "personal" ? "active" : ""}
                    onClick={() => setSkillMemoryType("personal")}
                    aria-pressed={skillMemoryType === "personal"}
                  >{t("My preference ")}</button>
                </div>
                <textarea
                  value={skillNoteDraft}
                  onChange={(event) => setSkillNoteDraft(event.target.value)}
                  placeholder={t("e.g. inspect raw-signal QC before trusting group separation")}
                  rows={2}
                />
              </label>
              <button
                type="button"
                className="skill-action"
                disabled={!skillNoteDraft.trim() || Boolean(busy)}
                onClick={() => void rememberSkillNote()}
              >{t("Save ")}</button>

              <label className="skill-field">
                <span>{t("Learn from a file, folder, or URL")}</span>
                <small className="skill-help">{t("Extract a reusable note from reference material. Use non-sensitive documents, not patient measurements; this does not run an analysis.")}</small>
                <input
                  value={skillSourceDraft}
                  onChange={(event) => setSkillSourceDraft(event.target.value)}
                  placeholder={t("file, folder, or URL")}
                />
              </label>
              <button
                type="button"
                className="skill-action secondary"
                disabled={!skillSourceDraft.trim() || Boolean(busy)}
                onClick={() => void ingestSkillSourceFromDraft()}
              >{t("Learn ")}</button>

              {skillStatus && <p className="skill-status">{t(skillStatus)}</p>}
            </div>
          </div>
        </section>
      </div>

      <div className="resize-handle left-resizer" role="separator" aria-label={t("Resize workspace panel")} onPointerDown={(event) => startResize("left", event)} />

      <aside className={`skill-preview-panel${skillPreviewOpen ? " open" : ""}`} aria-label={t("Selected skill guidance")} aria-hidden={!skillPreviewOpen}>
        <div className="skill-preview-surface">
          <header className="skill-preview-header">
            <div><small>{t("Skills")}</small><h2>{t(skillLibrary?.catalog?.find(item => item.key === selectedSkillKey)?.title || selectedSkill?.title || "Selected skill guidance")}</h2></div>
            <button type="button" ref={skillCloseRef} aria-label={t("Close skill preview")} onClick={() => { setSkillPreviewOpen(false); skillTriggerRef.current?.focus({ preventScroll: true }); }}>×</button>
          </header>
          <div className="skill-preview-content" aria-busy={!loadedSkill && !skillPreviewError}>
            {skillPreviewError ? <p role="alert">{skillPreviewError}</p> : loadedSkill ? <MarkdownText text={loadedSkill.body} compact /> : <p role="status">{t("Loading skill guidance...")}</p>}
          </div>
          <footer className="skill-preview-actions">
            {loadedSkill?.reference && <button type="button" onClick={() => void selectProfessionalSkill(loadedSkill.key)}>{t("Back to skill guidance")}</button>}
            {loadedSkill?.references.filter(reference => reference !== loadedSkill.reference).map(reference => <button type="button" key={reference} title={reference} onClick={() => void selectProfessionalSkill(loadedSkill.key, reference)}>{t("Read ")}{reference}</button>)}
            <button type="button" disabled={!loadedSkill || !selectedSkill || interactionLocked} onClick={() => void askAboutSelectedSkill()}>{t("Discuss this skill")}</button>
          </footer>
        </div>
      </aside>

      <section className="conversation-pane">
        <header className="hero-bar">
          <div>
            <p className="scrollable-path" title={session?.active_path || ""}>
              {isRestoringWorkspace && displayDataSources.length === 0 ? t("Reconnecting · {0}", { 0: restoringWorkspacePath || "" }) : displayDataSources.length ? `${displaySourceLabel}${displaySourcePath ? ` · ${displaySourcePath}` : ""}` : session?.active_path || t("No dataset selected")}
            </p>
            <h2>{isJointSession ? t("Joint conversation") : t("Conversation")}</h2>
            {conversations.find(c=>c.id===activeConversationId)?.linkedSources && <div className="linked-context-sources">
              <span>{t("Linked tasks")}:</span>
              {conversations.find(c=>c.id===activeConversationId)!.linkedSources!.map(source=>{
                const original=conversations.find(c=>c.id===source.id);
                return <button type="button" key={source.id} disabled={!original} title={original ? source.title : t("Original task is unavailable; its handoff is retained")}
                  onClick={()=>original && setActiveConversation(original)}>{source.title}</button>;
              })}
            </div>}
          </div>
          <UpdateControl />
        </header>

        {error && (
          <div
            key={error}
            className={errorHovered ? "notice paused" : "notice"}
            onMouseEnter={() => setErrorHovered(true)}
            onMouseLeave={() => setErrorHovered(false)}
          >
            {t(error)}
          </div>
        )}

        <div className="conversation-scroll" ref={conversationScrollRef} onScroll={handleConversationScroll} tabIndex={0}>
          {messages.length === 0 && !interactionLocked && events.length === 0 && !executionBrief && (
            <section className="conversation-empty-onboarding" aria-label={t("Getting started")}>
              <LiquidAgentMark className="empty-onboarding-logo" />
              <div>
                <span>{t("Local liquid-biopsy agent")}</span>
                <h3>{t("Start with a dataset folder, or ask a question first.")}</h3>
                <p>{t("Attach data when you are ready. Liquid Agent will scan available files, propose a safe plan, run valid steps, and keep the results visible here. ")}</p>
              </div>
              <div className="empty-onboarding-actions">
                <button type="button" onClick={startNewConversation}>{t("New chat")}</button>
                <button type="button" onClick={() => window.open(
                  `/docs/${currentLanguage() === "zh-CN" ? "zh" : "en"}/getting-started/installation/`,
                  "_blank", "noopener,noreferrer"
                )}>{t("Portal guide")}</button>
              </div>
            </section>
          )}

          {messages.map((message, index) => (
            <Fragment key={`${message.role}-${index}`}><article className={`message ${message.role}`}>
              <div className={message.role === "agent" ? "avatar agent-avatar" : "avatar"}>{message.role === "agent" ? <LiquidAgentMark className="avatar-logo" /> : "U"}</div>
              <div>
                {editingIndex === index ? (
                  <form
                    className="edit-message"
                    onSubmit={(event) => {
                      event.preventDefault();
                      void saveEditedMessage();
                    }}
                  >
                    <textarea
                      aria-label={t("Edit message")}
                      autoFocus
                      rows={4}
                      value={editingDraft}
                      onChange={(event) => setEditingDraft(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === "Escape" && !event.nativeEvent.isComposing) {
                          event.preventDefault();
                          cancelEditMessage();
                        }
                      }}
                    />
                    <small className="edit-help">{t("Resending replaces later replies and continues from this message.")}</small>
                    <span>
                      <button type="submit" disabled={!editingDraft.trim() || interactionLocked}>{t("Save and resend")}</button>
                      <button type="button" onClick={cancelEditMessage}>{t("Cancel")}</button>
                    </span>
                  </form>
                ) : (
                  <>
                    {message.role === "agent" && formatThoughtDuration(message.responseMs) && (
                      <span className="thought-time">
                        {formatThoughtDuration(message.responseMs)}
                      </span>
                    )}
                    {message.title && <h3>{t(message.title)}</h3>}
                    {message.images?.length ? <div className="chat-image-attachments">{message.images.map(im=><a key={im.path} href={`/api/agent/threads/${activeConversationId}/image?path=${encodeURIComponent(im.path)}`} target="_blank" rel="noreferrer"><img src={`/api/agent/threads/${activeConversationId}/image?path=${encodeURIComponent(im.path)}`} alt={im.name} /></a>)}</div> : null}
                    {message.files?.length ? <div className="chat-file-attachments">{message.files.filter(file=>/^upload:[0-9a-f]{32}$/.test(file.attachment_id || "")).map(file=><button key={file.attachment_id} type="button" className="chat-file-attachment" disabled={interactionLocked} onClick={()=>{
                      const conversationId=activeConversationId;
                      if(!conversationId)return;
                      const prompt="Inspect only the explicitly selected uploaded file. Summarize its known schema roles and sample/record counts; do not run analysis, create a plan, register a source or read other files.";
                      const nextMessages:ChatMessage[]=[...messages,{role:"user",body:`${t("Review attachment")}: ${file.name}`,files:[file]}];
                      setMessages(nextMessages);updateConversationMessages(conversationId,nextMessages);
                      void sendMessage(prompt,nextMessages,conversationId,{attachmentIds:[file.attachment_id!]});
                    }}>{t("Review attachment")}: {file.name}</button>)}</div> : null}
                    <MarkdownText text={message.body} compact resolveArtifact={message.role === "agent" ? resolveResultArtifact : undefined} />
                    {message.role === "user" && !interactionLocked && (
                      <button type="button" className="edit-trigger" onClick={() => beginEditMessage(index, message.body)}>{t("Edit ")}</button>
                    )}
                  </>
                )}
              </div>
            </article>
            <SkillReviews review={skillReviews} items={skillReviews.atMessage(index)} />
            </Fragment>
          ))}

          {assistantPending && (
            <article className="message agent pending-message">
              <div className="avatar agent-avatar"><LiquidAgentMark className="avatar-logo" /></div>
              <div>
                <h3>{t("Working")}</h3>
                {agentProgress && <p className="agent-live-preview" aria-live="polite">{t(agentProgress)}</p>}
                <span className="typing-dots" aria-label={t("Thinking")}>
                  <i />
                  <i />
                  <i />
                </span>
              </div>
            </article>
          )}

          {workflowSteps.length > 0 && showRunProgressPanels && (
            <section className="workflow-progress-card" aria-label={t("Workflow progress")}>
              <div className="workflow-progress-head">
                <span>{t("Workflow")}</span>
                <small>{t(jobStatus || "planning")}</small>
              </div>
              <div className="workflow-progress-list">
                {workflowSteps.slice(0, 8).map((step) => {
                  const status = step.runtime_status || step.status;
                  return (
                    <div className={`workflow-progress-step ${workflowStatusTone(status)}`} key={`${step.index}-${step.task_key}`}>
                      <span className="workflow-step-index">{step.index}</span>
                      <div>
                        <strong>{step.title}</strong>
                        <small>{t(workflowStatusLabel(status))}</small>
                        {step.expected_output && <p>{step.expected_output}</p>}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {showTransientExecutionBrief && (
            <article className="message agent summary-message">
              <div className="avatar agent-avatar"><LiquidAgentMark className="avatar-logo" /></div>
              <div>
                <h3>{t("Task execution brief")}</h3>
                <p>{executionBrief}</p>
              </div>
            </article>
          )}

          <SkillReviews review={skillReviews} items={messages.length ? [] : skillReviews.items} drawer />

          {showReasoningBrief && (
            <section className="reasoning-brief" aria-label={t("Reasoning brief")}>
              <div className="reasoning-head">
                <span>{t("Reasoning")}</span>
                <small>{t("live")}</small>
              </div>
              <div className="reasoning-feed">
                {reasoningFeed.map((event, index) => (
                  <p key={`${visibleRunEvents.length}-${event.kind}-brief-${index}`}>{reasoningBrief(event)}</p>
                ))}
              </div>
            </section>
          )}

          {showRunProgressPanels && (
            <details className="trace-card" open={traceOpen} onToggle={(e) => setTraceOpen(e.currentTarget.open)}>
              <summary>
                <span>{t("Recent Working Notes")}</span>
                <small>{Math.min(12, visibleRunEvents.length)}{t(" recent")}</small>
              </summary>
              <div className="trace-list">
                {visibleRunEvents.slice(-12).map((event, index) => (
                  <div key={`${event.kind}-${index}`} className={`trace-item ${event.kind || ""}`}>
                    <span />
                    <p>{eventLabel(event)}</p>
                  </div>
                ))}
              </div>
            </details>
          )}
          <div ref={conversationEndRef} className="conversation-end" aria-hidden="true" />
        </div>

        {(runIsActive || operationLabel) && (
          <section className={runCancelRequested ? "run-status-bar stopping" : "run-status-bar"} aria-live="polite">
            <div>
              <span className="run-status-title">{t(runIsActive ? visibleRunStatusLabel : operationLabel)}</span>
              <small>
                {runIsActive ? runForceStopAvailable ? t("Safe stop is still waiting; force stop is available and will run automatically if needed.") : t("Working through the current plan. Logs can scroll; this status stays visible.") : t("Inspecting the current workspace and updating the plan/results.")}
              </small>
            </div>
            <span className="typing-dots" aria-label={t(runIsActive ? visibleRunStatusLabel : operationLabel)}>
              <i />
              <i />
              <i />
            </span>
            {runIsActive && (
              <button
                type="button"
                className={runForceStopAvailable ? "run-stop-button force-ready" : "run-stop-button"}
                onClick={runForceStopAvailable ? () => void forceQuitLocalRun() : () => void cancelCurrentRun()}
                title={t(runStopButtonTitle(runCancelRequested, runForceStopAvailable))}
              >
                {t(runStopButtonLabel(runCancelRequested, runForceStopAvailable))}
              </button>
            )}
          </section>
        )}

        {showJumpToBottom && (
          <button
            type="button"
            className="jump-to-bottom"
            aria-label={t("Jump to latest message")}
            onPointerDown={jumpToLatestMessageFromButton}
            onMouseDown={jumpToLatestMessageFromButton}
            onClick={jumpToLatestMessageFromButton}
          >
            ↓
          </button>
        )}

        <form className="composer" onDragOver={e=>{if(e.dataTransfer.types.includes('Files'))e.preventDefault();}} onDrop={e=>{if(e.dataTransfer.files.length){e.preventDefault();addFiles(Array.from(e.dataTransfer.files));}}} onPaste={e=>{const files=Array.from(e.clipboardData.files);if(files.length){e.preventDefault();addFiles(files);}}} onSubmit={(event) => void submitPrompt(event)}>
          <input ref={fileInputRef} className="file-input" type="file" multiple onChange={addAttachmentDrafts} aria-label={t("Attach files")} />
          <button type="button" className="attach-button" aria-label={t("Attach image or file")} onClick={() => fileInputRef.current?.click()} disabled={interactionLocked}>
            +
          </button>
          <div className="composer-field">
            {slashMenuOpen && (
              <div className="slash-menu" role="menu" aria-label={t("Liquid Agent commands")}>
                {slashMenuCommands.map((item) => (
                  <button key={item.command} type="button" role="menuitem" onClick={() => void runSlashCommand(item.command)}>
                    <code>{item.command}</code>
                    <span>
                      <strong>{t(item.title)}</strong>
                      <small>{t(item.detail)}</small>
                    </span>
                  </button>
                ))}
              </div>
            )}
            {attachmentDrafts.length > 0 && (
              <div className="attachment-strip" aria-label={t("Staged attachments")}>
                {attachmentDrafts.map((file) => (
                  <span key={file.id}>
                    {file.type.startsWith("image/") && <img src={file.dataUrl} alt={file.name} />}
                    <span className="attachment-name" title={file.name}>{file.name}</span>
                    <button
                      type="button"
                      aria-label={t("Remove {0}", { 0: file.name })}
                      onClick={() => {setAttachmentError("");attachmentDraftsRef.current=attachmentDraftsRef.current.filter(item=>item.id!==file.id);setAttachmentDrafts(attachmentDraftsRef.current);}}
                    >
                      ✕
                    </button>
                  </span>
                ))}
              </div>
            )}
            {attachmentError && <p className="attachment-error" role="alert">{t(attachmentError)}</p>}
            {attachmentDrafts.some(f=>f.type.startsWith("image/")) && <p className="image-disclosure" role="status">{attachmentDrafts.filter(f=>f.type.startsWith("image/")).length >= 4
              ? t("4/4 images · Limit reached. Remove an image to replace it, or send your question.")
              : t("{0}/4 images · Add more, or type one question for all.", {0:String(attachmentDrafts.filter(f=>f.type.startsWith("image/")).length)})}{" "}{t("Attached images will be sent to the selected model server with your message.")}</p>}
            <textarea
              value={promptDraft}
              onChange={(e) => setPromptDraft(e.target.value)}
              onKeyDown={submitFromKeyboard}
              onCompositionStart={() => setIsComposing(true)}
              onCompositionEnd={() => setIsComposing(false)}
              placeholder={assistantPending ? t("Add guidance to the active turn...") : t("Message LiquidBiopsy...")}
              aria-label={t("Message LiquidBiopsy")}
              disabled={runIsActive}
            />
          </div>
          <div className="composer-model-switcher" ref={llmSwitcherRef}>
            <button type="button" ref={modelMenuTriggerRef} className="composer-model-button" onClick={openLlmSelector} disabled={interactionLocked || busy !== null} aria-expanded={llmMenuOpen} aria-label={t("Select LLM")}>
              {selectedModelLabel}
            </button>
            {llmMenuOpen && (
              <div className="llm-menu" role="menu">
                <div className="llm-menu-options">
                {standardLlmMenuChoices.map((choice) => (
                  <button
                    key={`${choice.provider}:${choice.model}`}
                    type="button"
                    role="menuitem"
                    className={`llm-model-option${choice.provider === currentProvider && choice.model === modelSelection ? " selected" : ""}`}
                    onClick={() => void selectLlmChoice(choice)}
                  >
                    <strong>{llmChoiceName(choice)}</strong>
                    <small className={choice.provider === "local" || savedLlmEntry(choice.provider)?.api_key_configured ? "key-ready" : "key-needed"}>
                      {choice.provider === "local" ? t("Local") : savedLlmEntry(choice.provider)?.api_key_configured ? t("key ready") : t("key needed")}
                    </small>
                  </button>
                ))}
                {localMenuModels.map(model => <div key={`managed:${model.id}`} className={`llm-local-progress-row is-${model.status}${model.installed ? " is-installed" : ""}`} role="menuitem">
                  <button type="button" className="llm-local-select" disabled={!model.installed} onClick={() => void selectLlmChoice({ provider:"local", label:model.display_name, model:model.id, resolved_model:model.display_name })}>
                    <strong>{model.display_name}</strong>
                    <small>{localModelStatus(model, true)}</small>
                  </button>
                  <span className="llm-local-row-action">
                    {["preparing", "downloading"].includes(model.status) && <button type="button" aria-label={t("Pause {0}", {0:model.display_name})} onClick={() => void localCatalogAction(model.id, "pause")}>{localModelIcon("pause")}</button>}
                    {model.status === "paused" && <><button type="button" aria-label={t("Continue {0}", {0:model.display_name})} onClick={() => void localCatalogAction(model.id, "resume")}>{localModelIcon("resume")}</button><button type="button" aria-label={t("Abandon {0}", {0:model.display_name})} onClick={() => void localCatalogAction(model.id, "abandon")}>{localModelIcon("abandon")}</button></>}
                    {["finalizing", "cancelling"].includes(model.status) && localModelIcon("working")}
                    {model.status === "failed" && <button type="button" title={model.message} aria-label={t("Install {0}", {0:model.display_name})} onClick={() => void localCatalogAction(model.id, "install")}>{localModelIcon("install")}</button>}
                    {model.installed && model.completion_unread && <span className="llm-local-complete" aria-label={t("Installation complete")}>{localModelIcon("done")}</span>}
                  </span>
                  <span className="llm-local-progress" aria-hidden="true"><span style={{width:`${Math.max(0,Math.min(100,model.progress*100))}%`}} /></span>
                </div>)}
                </div>
                <div className="llm-menu-actions">
                <button type="button" role="menuitem" className="llm-menu-manage" onClick={() => { setLocalModelsOpen(true); void loadLocalCatalog(); }}><strong>{t("Manage local models")}</strong></button>
                <button type="button" role="menuitem" className="llm-menu-manage" onClick={() => void openLlmKeyManager()}>
                  <strong>{t("Manage keys")}</strong>
                  <small>{t("Named keys and provider defaults")}</small>
                </button>
                </div>
              </div>
            )}
          </div>
          {assistantPending && promptDraft.trim() && (
            <button type="submit" className="composer-model-button" aria-label={t("Guide active turn")} disabled={!agentCanSteer} title={agentCanSteer ? t("Send guidance to the current turn") : t("Connecting; guidance will be available shortly")}>{t("Guide")}</button>
          )}
          <button
            type={interactionLocked ? "button" : "submit"}
            className={interactionLocked ? "send-button stop-button" : "send-button"}
            aria-label={interactionLocked ? t("Stop current operation") : t("Send message")}
            disabled={!interactionLocked && (isAnyBusy || (!promptDraft.trim() && attachmentDrafts.length === 0))}
            onClick={interactionLocked ? stopAssistant : undefined}
          >
            <svg className="composer-action-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              {interactionLocked
                ? <rect x="5" y="5" width="14" height="14" rx="1.5" fill="currentColor" />
                : <path d="M12 20V4M5.5 10.5 12 4l6.5 6.5" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />}
            </svg>
          </button>
        </form>
      </section>

      <div className="resize-handle" role="separator" aria-label={t("Resize results panel")} onPointerDown={(event) => startResize("right", event)} />

      <aside className="results-pane">
        <section className={`result-drawer ${resultsExpanded ? "expanded" : "collapsed"}`}>
          <button
            type="button"
            className="drawer-head"
            onClick={() => {
              setResultsOpen(!resultsExpanded);
              setRightPanelMode(resultsExpanded ? "plan" : "results");
            }}
            aria-expanded={resultsExpanded}
          >
            <span>
              <strong>{t("Results")}</strong>
              <small>
                {uiCount(displayResultItemCount || 0, "{count} result item", "{count} result items")}
              </small>
            </span>
            <b className="drawer-toggle-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" focusable="false">
                <path d="M7.2 9.4 12 14.2l4.8-4.8" />
              </svg>
            </b>
          </button>

          {resultsExpanded && (
            <div className="drawer-body" key={`${activeConversationId}:${previewArtifact?.path || activeResultsSignature}`}>
              {resultsHistory.length > 0 && (
                <div className="results-history" aria-label={t("Results history")}>
                  {resultsHistory.slice(0, 8).map((snapshot) => {
                    const isPendingDelete = pendingResultsDeleteId === snapshot.id;
                    const displayLabel = resultsSnapshotLabel(snapshot.payload, snapshot.createdAt);
                    return (
                      <div
                        key={snapshot.id}
                        className={[
                          "results-history-row",
                          snapshot.signature === activeResultsSignature ? "active" : "",
                          isPendingDelete ? "pending-delete" : "",
                        ].filter(Boolean).join(" ")}
                        data-results-snapshot-id={snapshot.id}
                        onPointerDownCapture={(event) => {
                          if ((event.target as HTMLElement).closest(".results-history-delete, .results-history-confirm-delete")) return;
                          restoreResultsSnapshot(snapshot, { manual: true });
                        }}
                        onClickCapture={(event) => {
                          if ((event.target as HTMLElement).closest(".results-history-delete, .results-history-confirm-delete")) return;
                          restoreResultsSnapshot(snapshot, { manual: true });
                        }}
                      >
                        {isPendingDelete && (
                          <button
                            type="button"
                            className="results-history-confirm-delete"
                            onClick={(event) => {
                              event.stopPropagation();
                              void deleteResultsSnapshot(snapshot.id);
                            }}
                            aria-label={t("Confirm delete {0}", { 0: displayLabel })}
                          >
                            ✕
                          </button>
                        )}
                        <div className="results-history-front">
                          <button
                            type="button"
                            className="results-history-open"
                            onClick={(event) => {
                              event.stopPropagation();
                              restoreResultsSnapshot(snapshot, { manual: true });
                            }}
                            title={displayLabel}
                          >
                            <strong>{displayLabel}</strong>
                            <small>
                              {uiCount(snapshot.artifactCount, "{count} result item", "{count} result items")} · {formatUiDate(snapshot.createdAt)}
                            </small>
                          </button>
                          {!isPendingDelete && (
                            <button
                              type="button"
                              className="results-history-delete"
                              onClick={(event) => {
                                event.stopPropagation();
                                requestResultsSnapshotDelete(snapshot.id);
                              }}
                              aria-label={t("Delete {0}", { 0: displayLabel })}
                            >
                              ✕
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {dismissedArtifactPaths.length > 0 && (
                <button type="button" className="restore-hidden-results" onClick={() => setDismissedArtifactPaths([])}>{t("Restore hidden results")}
                </button>
              )}

              {(displayResultEvaluation || evaluationId || ledgerCounts.length > 0) && (
                <section className="result-evaluation-card" aria-label={resultHistoryTitle}>
                  <div className="evaluation-card-head">
                    <span>{resultHistoryTitle}</span>
                    {evaluationId && <small>{evaluationId}</small>}
                  </div>
                  {displayResultEvaluation && (
                    <div className="evaluation-status-row">
                      <span>{compactIdentifier(displayResultEvaluation.scientific_signal) || t("current outputs")}</span>
                      <b>{compactIdentifier(displayResultEvaluation.qc_status) || t("reviewed")}</b>
                    </div>
                  )}
                  {displayResultFindings.length > 0 && (
                    <div className="evaluation-list">
                      <strong>{t("Findings")}</strong>
                      {displayResultFindings.map((finding, index) => (
                        <p key={`finding-${index}`}>{finding}</p>
                      ))}
                    </div>
                  )}
                  {displayResultFollowups.length > 0 && (
                    <div className="evaluation-list">
                      <strong>{t("Next follow-ups")}</strong>
                      {displayResultFollowups.map((followup, index) => (
                        <p key={`followup-${index}`}>{followup}</p>
                      ))}
                    </div>
                  )}
                  {displayMinimumContract.length > 0 && (
                    <div className="minimum-contract-list">
                      {displayMinimumContract.map((contract, index) => (
                        <span key={`${contract.data_situation || "contract"}-${index}`} className={contract.satisfied ? "satisfied" : "blocked"}>
                          {contract.satisfied ? t("done") : t("needs")} · {compactIdentifier(contract.data_situation) || t("minimum output")}
                        </span>
                      ))}
                    </div>
                  )}
                  {ledgerCounts.length > 0 && (
                    <div className="ledger-summary-row">
                      {ledgerCounts.map(label => <span key={label}>{label}</span>)}
                    </div>
                  )}
                </section>
              )}

              <div className="preview-card">
                {!previewArtifact && <div className="empty-state">{t("No report loaded yet.")}</div>}
                {previewArtifact && (
                  <div className="artifact-feedback-actions">
                    <button type="button" onClick={() => void askAboutSelectedArtifact("ask")} disabled={interactionLocked || Boolean(busy) || !resultsActionSessionId}>{t("Ask ")}</button>
                    <button type="button" onClick={() => void askAboutSelectedArtifact("next")} disabled={interactionLocked || Boolean(busy) || !resultsActionSessionId}>{t("Use for next step ")}</button>
                    {dropletReviewArtifact && resultsPreviewSessionId && activeConversationId && <button type="button" disabled={interactionLocked || Boolean(busy)} onClick={() => setDropletReview({ conversationId: activeConversationId, sessionId: resultsPreviewSessionId, artifactId: dropletReviewArtifact.id! })}>{t("Review droplets")}</button>}
                  </div>
                )}
                {previewArtifact?.mime.startsWith("image/") && resultArtifactsReady && resultsPreviewSessionId && (
                  <ImageViewer key={`${activeConversationId}:${previewArtifact.path}`} src={`/api/session/${resultsPreviewSessionId}/artifact?path=${encodeURIComponent(previewArtifact.path)}`} alt={previewArtifact.name} region={figureActions(`/api/session/${resultsPreviewSessionId}/artifact?path=${encodeURIComponent(previewArtifact.path)}`)} publication={publicationActions(`/api/session/${resultsPreviewSessionId}/artifact?path=${encodeURIComponent(previewArtifact.path)}`)} />
                )}
                {isPdfArtifact(previewArtifact) && resultsPreviewSessionId && <div className="publication-downloads"><a href={`/api/session/${resultsPreviewSessionId}/artifact?path=${encodeURIComponent(previewArtifact!.path)}&download=true`} download={previewArtifact!.name}>{t("Download PDF")}</a></div>}
                {previewArtifact && ((!resultsPreviewSessionId && isRestoringWorkspace) || filePreviewLoadingPath === previewArtifact.path) && (
                  <div className="empty-state compact">{t("Loading preview...")}</div>
                )}
                {previewArtifact && filePreviewError && filePreviewLoadingPath !== previewArtifact.path && (
                  <div className="preview-error">{t("Preview unavailable: ")}{filePreviewError}</div>
                )}
                {tablePreview && (
                  <div className="artifact-table-wrap">
                    <table className="artifact-table-preview">
                      <thead>
                        <tr>
                          {tablePreview.columns.map((column, columnIndex) => (
                            <th key={`${column}-${columnIndex}`}>{column}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {tablePreview.rows.map((row, rowIndex) => (
                          <tr key={`${previewArtifact?.path || "table"}-${rowIndex}`}>
                            {row.map((cell, cellIndex) => (
                              <td key={`${previewArtifact?.path || "table"}-${rowIndex}-${cellIndex}`}>{cell || "—"}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {(tablePreview.rowLimitHit || tablePreview.columnLimitHit) && (
                      <small className="artifact-table-note">{t("Preview trimmed")}{tablePreview.rowLimitHit ? t(" rows") : ""}{tablePreview.rowLimitHit && tablePreview.columnLimitHit ? t(" and") : ""}{tablePreview.columnLimitHit ? t(" columns") : ""}.
                      </small>
                    )}
                  </div>
                )}
                {activeFilePreview && !tablePreview && (
                  isReportTextArtifact(previewArtifact) ? (
                    <MarkdownText
                      text={`${activeFilePreview.content}${activeFilePreview.truncated ? "\n\n[truncated]" : ""}`}
                      artifactSessionId={resultsPreviewSessionId}
                      resolveArtifact={resolveResultArtifact}
                      figureActions={figureActions}
                      publicationActions={publicationActions}
                      resolveDownload={target => resolveResultDownload(target, previewArtifact?.path)}
                    />
                  ) : isPlainTextArtifact(previewArtifact) ? (
                    <pre>
                      {activeFilePreview.content}
                      {activeFilePreview.truncated ? "\n\n[truncated]" : ""}
                    </pre>
                  ) : null
                )}
                {showInlineFigures && resultsPreviewSessionId && (
                  <section className="inline-result-figures" aria-label={t("Generated result figures")}>
                    <h3>{t("Result figures")}</h3>
                    <div className="image-grid">
                      {visualArtifacts.map((artifact) => (
                        <button key={artifact.path} type="button" onClick={() => void loadFilePreview(artifact, undefined, { user: true })}>
                          <img src={`/api/session/${resultsPreviewSessionId}/artifact?path=${encodeURIComponent(artifact.path)}`} alt={artifact.name} />
                        </button>
                      ))}
                    </div>
                  </section>
                )}
                {tableArtifacts.length > 0 && !isReportTextArtifact(previewArtifact) && (
                  <section className="inline-result-tables" aria-label={t("Generated result tables")}>
                    <h3>{t("Result tables")}</h3>
                    <div>
                      {tableArtifacts.map((artifact) => (
                        <button key={artifact.path} type="button" onClick={() => void loadFilePreview(artifact, undefined, { user: true })}>
                          {artifactDisplayLabel(artifact)}
                        </button>
                      ))}
                    </div>
                  </section>
                )}
                {publicationArtifacts.length > 0 && resultsPreviewSessionId && <section className="publication-downloads" aria-label={t("Figure downloads")}>
                  <strong>{t("Figure downloads")}</strong>
                  {publicationArtifacts.map(artifact => <a key={artifact.path} href={`/api/session/${resultsPreviewSessionId}/artifact?path=${encodeURIComponent(artifact.path)}&download=true`} download={artifact.name}>{artifact.name}</a>)}
                </section>}
                {previewArtifact &&
                  !previewArtifact.mime.startsWith("image/") &&
                  !isPdfArtifact(previewArtifact) &&
                  !activeFilePreview &&
                  !isRestoringWorkspace &&
                  filePreviewLoadingPath !== previewArtifact.path &&
                  !filePreviewError && (
                    <div className="empty-state compact">{t("Select the result again if the preview does not load.")}</div>
                  )}
              </div>
            </div>
          )}
        </section>

        <section className={`plan-drawer ${planExpanded ? "expanded" : "collapsed"}`}>
          <button
            type="button"
            className="drawer-head"
            onClick={() => setRightPanelMode(planExpanded ? "results" : "plan")}
            aria-expanded={planExpanded}
          >
            <span>
              <strong>{t("Plan")}</strong>
              <small>
                {planIsLoading ? t("scanning") : activePlanSnapshot ? uiCount(activePlanSnapshot.stepCount || 1, "{count} step", "{count} steps") : hasDatasetContext ? t("no active plan") : t("attach data")}
              </small>
            </span>
            <b className="drawer-toggle-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" focusable="false">
                <path d="M7.2 9.4 12 14.2l4.8-4.8" />
              </svg>
            </b>
          </button>

          {planExpanded && (
            <div className="drawer-body plan-body">
              {planIsLoading && <div className="empty-state compact">{t("Scanning source files and building a runnable plan...")}</div>}
              {!planIsLoading && !activePlanSnapshot && (
                <div className="empty-state compact">
                  {hasDatasetContext ? t("No analysis plan yet.") : t("Attach a dataset folder to generate a plan.")}
                </div>
              )}
              {!planIsLoading && activePlanSnapshot && (
                <>
                  <button type="button" className="plan-history-open active" onClick={() => setRightPanelMode("plan")}>
                    <strong>{activePlanSnapshot.payload.plan_id ? `${t("Plan")} ${activePlanSnapshot.payload.plan_id.replace(/^plan_/, "")}` : `${t("Plan")} · ${formatUiDate(activePlanSnapshot.createdAt)}`}</strong>
                    <small>
                      {uiCount(activePlanSnapshot.stepCount || 1, "{count} planned step", "{count} planned steps")}
                    </small>
                  </button>
                  {(activePlanSnapshot.payload.plan_id || activePlanSnapshot.payload.skills_used?.length || displayPlanHistory.length > 0) && (
                    <div className="plan-meta-strip" aria-label={t("Plan ledger summary")}>
                      <span>{activePlanSnapshot.payload.plan_id || displayLedger?.current_plan_id || t("current plan")}</span>
                      {activePlanSnapshot.payload.skills_used?.length ? (
                        <span>
                          {uiCount(activePlanSnapshot.payload.skills_used.length, "{count} skill workflow", "{count} skill workflows")}
                        </span>
                      ) : null}
                      {displayPlanHistory.length > 0 ? (
                        <span>
                          {uiCount(displayPlanHistory.length, "{count} archived plan", "{count} archived plans")}
                        </span>
                      ) : null}
                    </div>
                  )}
                  <div className="plan-markdown-card">
                    <PlanSnapshotView snapshot={activePlanSnapshot} />
                    <div className="plan-run-row">
                      {(activePlanHasRunnableWork || runIsActive) ? (
                        <>
                          <button type="button" onClick={() => {
                            if (runIsActive) { void startAutopilot(); return; }
                            if (messageAbortRef.current || assistantPending) return;
                            const plan = activePlanSnapshot.payload;
                            const task = plan.tasks?.find(item => item.key === plan.recommended_task_key && item.ready)
                              || plan.tasks?.find(item => item.ready);
                            if (!task) return;
                            const conversationId = activeConversationId || createConversation("Analysis", activeWorkspaceId);
                            const prompt = `Run only ${task.title} (${task.key}) from the displayed plan. Read the actual results, then propose a focused next plan for my review without executing it. Continue using the conversational language of my preceding messages.`;
                            const nextMessages: ChatMessage[] = [...messages, { role: "user", body: prompt }];
                            setMessages(nextMessages);
                            updateConversationMessages(conversationId, nextMessages);
                            void sendMessage(prompt, nextMessages, conversationId);
                          }} disabled={!canRunAnalysis && !runIsActive}>
                            {runIsActive ? (runCancelRequested ? t("Stopping") : t("Stop run")) : t("Run next step")}
                          </button>
                          <small>{t("Runs the recommended step, refreshes Results, then regenerates the next plan from the new outputs. ")}</small>
                        </>
                      ) : (
                        <small className="plan-followup-note">{t("No runnable step remains in this plan. Ask a focused follow-up question, attach more data, or explicitly request a rerun. ")}</small>
                      )}
                    </div>
                  </div>
                  {displayPlanHistory.length > 0 && (
                    <section className="plan-archive-list" aria-label={t("Archived plans")}>
                      {[...displayPlanHistory].reverse().map((item) => {
                        const snapshot = createPlanSnapshot(item.snapshot || null);
                        return (
                          <details className="plan-archive-item" key={item.plan_id}>
                            <summary>{t("Plan {0} · archived", { 0: String(item.plan_id || "").replace(/^plan_/, "") })}</summary>
                            {snapshot ? <PlanSnapshotView snapshot={snapshot} /> : <p>{item.why_this_plan_is_new || t("Historical plan retained in the conversation ledger.")}</p>}
                          </details>
                        );
                      })}
                    </section>
                  )}
                </>
              )}
            </div>
          )}
        </section>

      </aside>
    </main>
  );
}
