# Usuário lab-terraform (bootstrap/aws.sh), que só alcança esta região.
provider "aws" {
  profile = "lab"
  region  = "eu-central-1"

  default_tags {
    tags = {
      env         = "lab"
      experimento = "aws-base"
    }
  }
}
