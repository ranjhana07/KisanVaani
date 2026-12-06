terraform {
  required_version = ">= 1.6"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # State holds the generated database password (it is also in Secret Manager). Keep state in an
  # encrypted, access-controlled bucket, never in the repository:
  # backend "gcs" {
  #   bucket = "<your-terraform-state-bucket>"
  #   prefix = "kisanvaani"
  # }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
