pipeline {
    agent { label 'linux && docker' }

    parameters {
        booleanParam(name: 'DEPLOY', defaultValue: false, description: 'Deploy validated main build to ECS')
        string(name: 'ECS_MIGRATION_DATABASE_SECRET_ARN', defaultValue: '', description: 'Secrets Manager ARN for the migration role database URL')
    }

    environment {
        AWS_REGION  = 'ap-south-1'
        ECR_REPO    = 'order-inventory-system'
        ECS_CLUSTER = 'order-inventory-cluster'
        ECS_SERVICE = 'order-inventory-service'
        COMPOSE_PROJECT_NAME = "inventory-ci-${env.BUILD_NUMBER}-${env.EXECUTOR_NUMBER}"
        COMPOSE_SECRET_KEY = 'local-ci-only'
    }

    options {
        skipDefaultCheckout()
        timestamps()
        disableConcurrentBuilds()
        timeout(time: 35, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20'))
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                script {
                    env.IMAGE_TAG = sh(script: 'git rev-parse HEAD', returnStdout: true).trim()
                }
            }
        }

        stage('Quality and PostgreSQL tests') {
            steps {
                sh 'docker compose run --rm tests'
            }
            post {
                always {
                    junit allowEmptyResults: true, testResults: 'report.xml'
                    sh 'docker compose --profile test down --volumes'
                }
            }
        }

        stage('Build Docker image') {
            steps {
                sh 'docker build --pull -t "$ECR_REPO:$IMAGE_TAG" .'
            }
        }

        stage('Migrate and deploy to ECS') {
            when {
                allOf {
                    branch 'main'
                    expression { params.DEPLOY }
                }
            }
            steps {
                sh 'sh ecs/deploy.sh'
            }
        }
    }
}
