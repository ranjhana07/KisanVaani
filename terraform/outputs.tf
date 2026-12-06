output "frontend_url" {
  description = "The public web app."
  value       = google_cloud_run_v2_service.frontend.uri
}

output "api_url" {
  description = "Internal only: reachable from the frontend through the VPC."
  value       = google_cloud_run_v2_service.api.uri
}

output "speech_url" {
  description = "Internal only: reachable from the api through the VPC."
  value       = google_cloud_run_v2_service.speech.uri
}

output "registry" {
  description = "Push the CI-built images here."
  value       = local.registry
}

output "db_connection_name" {
  value = google_sql_database_instance.pg.connection_name
}

output "buckets" {
  description = "Upload the data pack and the Hugging Face cache here before running the loader job."
  value = {
    data_pack = google_storage_bucket.data_pack.name
    index     = google_storage_bucket.index.name
    models    = google_storage_bucket.models.name
  }
}
