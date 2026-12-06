variable "project_id" {
  description = "GCP project to deploy into."
  type        = string
}

variable "region" {
  description = "Region for every resource. Mumbai: closest to the cooperative's farmers (MP, Maharashtra, Telangana, Tamil Nadu)."
  type        = string
  default     = "asia-south1"
}

variable "image_tag" {
  description = "Tag of the api, speech and frontend images in Artifact Registry (CI tags them with the commit SHA)."
  type        = string
}

variable "voice_languages" {
  description = "Languages with voice switched on (speech to text and read-aloud), comma-separated."
  type        = string
  default     = "ta"
}

variable "gemini_model" {
  description = "Gemini model for intent classification and grounded answers."
  type        = string
  default     = "gemini-3.8-flash"
}

variable "gemini_key_ready" {
  description = "Set to true once a version of the gemini-api-key secret has been added (gcloud secrets versions add). Without it the API runs with keyword routing only."
  type        = bool
  default     = false
}

variable "db_tier" {
  description = "Cloud SQL machine type. 1 vCPU / 3.75 GB holds the 17 tables easily."
  type        = string
  default     = "db-custom-1-3840"
}

variable "api_max_instances" {
  description = "Upper limit on API instances (caps the cost of a traffic spike)."
  type        = number
  default     = 10
}

variable "speech_min_instances" {
  description = "Speech instances kept warm. 0 saves money; the first spoken question then waits for a cold start (model load measured at ~20 s on a laptop CPU, plus the read from the models bucket)."
  type        = number
  default     = 0
}

variable "speech_max_instances" {
  description = "Upper limit on speech instances (each needs ~3 GB for IndicConformer plus the voices)."
  type        = number
  default     = 4
}
