import type { components } from "./schema";

type Schemas = components["schemas"];

export type DocumentOut = Schemas["DocumentOut"];
export type DocumentDetail = Schemas["DocumentDetail"];
export type DocumentList = Schemas["DocumentListOut"];
export type DocumentStatus = Schemas["DocumentStatus"];
export type UploadResponse = Schemas["UploadResponse"];
export type StatusOut = Schemas["StatusOut"];
export type PageOut = Schemas["PageOut"];
export type JobOut = Schemas["JobOut"];
export type StatsOut = Schemas["StatsOut"];

export type InvoiceOut = Schemas["InvoiceOut"];
export type InvoiceBrief = Schemas["InvoiceBrief"];
export type InvoiceList = Schemas["InvoiceListOut"];
export type InvoiceCorrection = Schemas["InvoiceCorrection"];
export type LineItemOut = Schemas["LineItemOut"];
export type IssueOut = Schemas["IssueOut"];

export type SearchResponse = Schemas["SearchResponse"];
export type SearchHit = Schemas["SearchHit"];
export type ReconcileResponse = Schemas["ReconcileResponse"];

export type { components, paths } from "./schema";
