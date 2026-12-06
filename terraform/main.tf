# KisanVaani on Google Cloud (not deployed; written for the brief and checked with
# `terraform validate` in CI). Same services as docker-compose.yml:
#
#   frontend  Cloud Run, public           -> api      (Direct VPC egress; the api is internal-only)
#   api       Cloud Run, internal only    -> speech   (internal-only), Cloud SQL, Gemini
#   speech    Cloud Run, internal only       STT/TTS models read from the models bucket
#   loader    Cloud Run job                  data pack bucket -> Cloud SQL + vector index bucket
#
# No credential is written here: the database password is generated and kept in Secret Manager;
# the Gemini key is added to its secret by hand (see var.gemini_key_ready).

locals {
  registry = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
  db_env = {
    POSTGRES_USER = google_sql_user.app.name
    POSTGRES_DB   = google_sql_database.kisanvaani.name
    POSTGRES_HOST = "/cloudsql/${google_sql_database_instance.pg.connection_name}"
    POSTGRES_PORT = "5432"
  }
  # Mount points used by the containers (the same paths as in docker-compose.yml)
  data_pack_path = "/app/KisanVaani_Assignment/kisanvaani-data-pack"
}

# ---- APIs ------------------------------------------------------------------------------------

resource "google_project_service" "apis" {
  for_each = toset([
    "run.googleapis.com",
    "sqladmin.googleapis.com",
    "secretmanager.googleapis.com",
    "artifactregistry.googleapis.com",
    "compute.googleapis.com",
    "storage.googleapis.com",
  ])
  service            = each.value
  disable_on_destroy = false
}

# ---- images ----------------------------------------------------------------------------------

resource "google_artifact_registry_repository" "images" {
  repository_id = "kisanvaani"
  location      = var.region
  format        = "DOCKER"
  description   = "api, speech and frontend images (built by CI)"
  depends_on    = [google_project_service.apis]
}

# ---- network: lets the frontend reach the internal-only api, and the api the speech service ----

resource "google_compute_network" "vpc" {
  name                    = "kisanvaani"
  auto_create_subnetworks = false
  depends_on              = [google_project_service.apis]
}

resource "google_compute_subnetwork" "run" {
  name                     = "kisanvaani-run"
  network                  = google_compute_network.vpc.id
  region                   = var.region
  ip_cidr_range            = "10.20.0.0/24"
  private_ip_google_access = true
}

# ---- database --------------------------------------------------------------------------------

resource "google_sql_database_instance" "pg" {
  name                = "kisanvaani-pg"
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = true # farmer records: never removed by a plan

  settings {
    tier              = var.db_tier
    availability_type = "ZONAL"
    disk_type         = "PD_SSD"
    disk_size         = 10

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
    }

    ip_configuration {
      # Reached only through the Cloud SQL connector (IAM-authorised); no authorised networks.
      ipv4_enabled = true
      ssl_mode     = "ENCRYPTED_ONLY"
    }

    database_flags {
      name  = "log_min_duration_statement"
      value = "1000"
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_sql_database" "kisanvaani" {
  name     = "kisanvaani"
  instance = google_sql_database_instance.pg.name
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "google_sql_user" "app" {
  name     = "kisanvaani_app"
  instance = google_sql_database_instance.pg.name
  password = random_password.db.result
}

# ---- secrets ---------------------------------------------------------------------------------

resource "google_secret_manager_secret" "db_password" {
  secret_id = "kisanvaani-db-password"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "db_password" {
  secret      = google_secret_manager_secret.db_password.id
  secret_data = random_password.db.result
}

# The value is added by hand, never by Terraform:
#   gcloud secrets versions add gemini-api-key --data-file=-
resource "google_secret_manager_secret" "gemini_key" {
  secret_id = "gemini-api-key"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

# ---- buckets ---------------------------------------------------------------------------------

resource "google_storage_bucket" "data_pack" {
  name                        = "${var.project_id}-kisanvaani-data-pack"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning {
    enabled = true # every version of the source data stays available
  }
}

resource "google_storage_bucket" "index" {
  name                        = "${var.project_id}-kisanvaani-index"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
}

# Hugging Face cache: the retrieval embeddings, IndicConformer (gated: downloaded once with the
# developer's own login) and the MMS-TTS voices. Copied up once; read-only for every service.
resource "google_storage_bucket" "models" {
  name                        = "${var.project_id}-kisanvaani-models"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
}

# ---- service accounts: one per service, least privilege --------------------------------------

resource "google_service_account" "sa" {
  for_each     = toset(["api", "speech", "frontend", "loader"])
  account_id   = "kisanvaani-${each.value}"
  display_name = "KisanVaani ${each.value}"
}

resource "google_project_iam_member" "sql_client" {
  for_each = toset(["api", "loader"])
  project  = var.project_id
  role     = "roles/cloudsql.client"
  member   = "serviceAccount:${google_service_account.sa[each.value].email}"
}

resource "google_secret_manager_secret_iam_member" "db_password" {
  for_each  = toset(["api", "loader"])
  secret_id = google_secret_manager_secret.db_password.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.sa[each.value].email}"
}

resource "google_secret_manager_secret_iam_member" "gemini_key" {
  secret_id = google_secret_manager_secret.gemini_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.sa["api"].email}"
}

resource "google_storage_bucket_iam_member" "data_pack_read" {
  bucket = google_storage_bucket.data_pack.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.sa["loader"].email}"
}

resource "google_storage_bucket_iam_member" "index_write" {
  bucket = google_storage_bucket.index.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.sa["loader"].email}"
}

resource "google_storage_bucket_iam_member" "index_read" {
  bucket = google_storage_bucket.index.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.sa["api"].email}"
}

resource "google_storage_bucket_iam_member" "models_read" {
  for_each = toset(["api", "speech", "loader"])
  bucket   = google_storage_bucket.models.name
  role     = "roles/storage.objectViewer"
  member   = "serviceAccount:${google_service_account.sa[each.value].email}"
}

# ---- loader: one-shot job, run after each data pack change -----------------------------------
#   gcloud run jobs execute kisanvaani-loader --region asia-south1 --wait

resource "google_cloud_run_v2_job" "loader" {
  name                = "kisanvaani-loader"
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account       = google_service_account.sa["loader"].email
      execution_environment = "EXECUTION_ENVIRONMENT_GEN2"
      timeout               = "1800s"
      max_retries           = 1

      volumes {
        name = "cloudsql"
        cloud_sql_instance {
          instances = [google_sql_database_instance.pg.connection_name]
        }
      }
      volumes {
        name = "data-pack"
        gcs {
          bucket    = google_storage_bucket.data_pack.name
          read_only = true
        }
      }
      volumes {
        name = "index"
        gcs {
          bucket    = google_storage_bucket.index.name
          read_only = false
        }
      }
      volumes {
        name = "models"
        gcs {
          bucket    = google_storage_bucket.models.name
          read_only = true
        }
      }

      containers {
        image   = "${local.registry}/api:${var.image_tag}"
        command = ["sh", "-c"]
        # Chroma uses SQLite, which needs a local disk: build the index locally, then copy it up.
        args = [join(" && ", [
          "python -m kisanvaani.structured_ingest",
          "python -m kisanvaani.feeds",
          "python -m kisanvaani.vector_store",
          "cp -r /tmp/chroma/. /index/",
        ])]

        resources {
          limits = {
            cpu    = "2"
            memory = "4Gi"
          }
        }

        dynamic "env" {
          for_each = local.db_env
          content {
            name  = env.key
            value = env.value
          }
        }
        env {
          name = "POSTGRES_PASSWORD"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.db_password.secret_id
              version = "latest"
            }
          }
        }
        env {
          name  = "CHROMA_DIR"
          value = "/tmp/chroma"
        }
        env {
          name  = "HF_HUB_OFFLINE"
          value = "1"
        }
        env {
          name  = "TESSERACT_CMD"
          value = "/usr/bin/tesseract"
        }

        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
        volume_mounts {
          name       = "data-pack"
          mount_path = local.data_pack_path
        }
        volume_mounts {
          name       = "index"
          mount_path = "/index"
        }
        volume_mounts {
          name       = "models"
          mount_path = "/models"
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_version.db_password]
}

# ---- speech service --------------------------------------------------------------------------

resource "google_cloud_run_v2_service" "speech" {
  name                = "kisanvaani-speech"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  deletion_protection = false

  template {
    service_account                  = google_service_account.sa["speech"].email
    execution_environment            = "EXECUTION_ENVIRONMENT_GEN2"
    timeout                          = "120s"
    max_instance_request_concurrency = 2 # one transcription at a time per model; TTS alongside

    scaling {
      min_instance_count = var.speech_min_instances
      max_instance_count = var.speech_max_instances
    }

    volumes {
      name = "models"
      gcs {
        bucket    = google_storage_bucket.models.name
        read_only = true
      }
    }

    containers {
      image = "${local.registry}/speech:${var.image_tag}"
      ports {
        container_port = 8100
      }
      resources {
        limits = {
          cpu    = "4"
          memory = "8Gi"
        }
        cpu_idle          = true
        startup_cpu_boost = true
      }
      env {
        name  = "VOICE_LANGUAGES"
        value = var.voice_languages
      }
      env {
        name  = "HF_HOME"
        value = "/models"
      }
      volume_mounts {
        name       = "models"
        mount_path = "/models"
      }
      startup_probe {
        http_get {
          path = "/health"
          port = 8100
        }
        period_seconds    = 5
        failure_threshold = 24
      }
    }
  }
}

# ---- api service -----------------------------------------------------------------------------

resource "google_cloud_run_v2_service" "api" {
  name                = "kisanvaani-api"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  deletion_protection = false

  template {
    service_account                  = google_service_account.sa["api"].email
    execution_environment            = "EXECUTION_ENVIRONMENT_GEN2"
    timeout                          = "180s"
    max_instance_request_concurrency = 20

    scaling {
      min_instance_count = 0
      max_instance_count = var.api_max_instances
    }

    vpc_access {
      network_interfaces {
        network    = google_compute_network.vpc.id
        subnetwork = google_compute_subnetwork.run.id
      }
      egress = "ALL_TRAFFIC" # so the call to the internal-only speech service stays inside
    }

    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [google_sql_database_instance.pg.connection_name]
      }
    }
    volumes {
      name = "index"
      gcs {
        bucket    = google_storage_bucket.index.name
        read_only = true
      }
    }
    volumes {
      name = "models"
      gcs {
        bucket    = google_storage_bucket.models.name
        read_only = true
      }
    }

    containers {
      image = "${local.registry}/api:${var.image_tag}"
      ports {
        container_port = 8000
      }
      resources {
        limits = {
          cpu    = "2"
          memory = "4Gi"
        }
        cpu_idle          = true
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = local.db_env
        content {
          name  = env.key
          value = env.value
        }
      }
      env {
        name = "POSTGRES_PASSWORD"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.db_password.secret_id
            version = "latest"
          }
        }
      }
      dynamic "env" {
        for_each = var.gemini_key_ready ? [1] : []
        content {
          name = "GEMINI_API_KEY"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.gemini_key.secret_id
              version = "latest"
            }
          }
        }
      }
      env {
        name  = "GEMINI_MODEL"
        value = var.gemini_model
      }
      env {
        name  = "VOICE_LANGUAGES"
        value = var.voice_languages
      }
      env {
        name  = "SPEECH_SERVICE_URL"
        value = google_cloud_run_v2_service.speech.uri
      }
      # The index is opened from a local copy (Chroma uses SQLite, which cannot run on a bucket):
      # the entrypoint copies CHROMA_SEED_DIR into CHROMA_DIR before the server starts.
      env {
        name  = "CHROMA_SEED_DIR"
        value = "/index"
      }
      env {
        name  = "CHROMA_DIR"
        value = "/tmp/chroma"
      }
      env {
        name  = "HF_HOME"
        value = "/models"
      }
      env {
        name  = "HF_HUB_OFFLINE"
        value = "1"
      }

      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }
      volume_mounts {
        name       = "index"
        mount_path = "/index"
      }
      volume_mounts {
        name       = "models"
        mount_path = "/models"
      }

      startup_probe {
        http_get {
          path = "/health"
          port = 8000
        }
        period_seconds    = 5
        failure_threshold = 24
      }
    }
  }

  depends_on = [google_secret_manager_secret_version.db_password]
}

# ---- frontend --------------------------------------------------------------------------------

resource "google_cloud_run_v2_service" "frontend" {
  name                = "kisanvaani-frontend"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account  = google_service_account.sa["frontend"].email
    session_affinity = true # Streamlit keeps each farmer's session on one instance

    scaling {
      min_instance_count = 0
      max_instance_count = 5
    }

    vpc_access {
      network_interfaces {
        network    = google_compute_network.vpc.id
        subnetwork = google_compute_subnetwork.run.id
      }
      egress = "ALL_TRAFFIC" # reaches the internal-only api
    }

    containers {
      image = "${local.registry}/frontend:${var.image_tag}"
      ports {
        container_port = 8501
      }
      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
        cpu_idle = true
      }
      env {
        name  = "BACKEND_URL"
        value = google_cloud_run_v2_service.api.uri
      }
      env {
        name  = "VOICE_LANGUAGES"
        value = var.voice_languages
      }
    }
  }
}

# The api and speech services accept requests only from inside the VPC (ingress above), so the
# network is their boundary; the frontend is the one public entry point.
resource "google_cloud_run_v2_service_iam_member" "invoker" {
  for_each = {
    frontend = google_cloud_run_v2_service.frontend.name
    api      = google_cloud_run_v2_service.api.name
    speech   = google_cloud_run_v2_service.speech.name
  }
  name     = each.value
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}
