output "nos" {
  description = "Nome => id da instância, o destino do túnel SSH"
  value       = { for nome, no in aws_instance.no : nome => no.id }
}
