#!/bin/sh
set +x
set -eu

: "${AWS_REGION:?}"
: "${ECR_REPO:?}"
: "${ECS_CLUSTER:?}"
: "${ECS_SERVICE:?}"
: "${IMAGE_TAG:?}"
: "${ECS_MIGRATION_DATABASE_SECRET_ARN:?}"

work_dir=$(mktemp -d)
trap 'rm -r -- "$work_dir"' EXIT
export DOCKER_CONFIG="$work_dir/docker"
export AWS_DEFAULT_REGION="$AWS_REGION"
export AWS_PAGER=""

account=$(aws sts get-caller-identity --query Account --output text)
registry="${account}.dkr.ecr.${AWS_REGION}.amazonaws.com"
image="$registry/$ECR_REPO:$IMAGE_TAG"
aws ecr get-login-password | docker login --username AWS --password-stdin "$registry"
docker tag "$ECR_REPO:$IMAGE_TAG" "$image"
docker push "$image"

digest=$(aws ecr describe-images --repository-name "$ECR_REPO" \
    --image-ids "imageTag=$IMAGE_TAG" --query 'imageDetails[0].imageDigest' --output text)
case "$digest" in sha256:*) ;; *) echo "ECR image digest unavailable." >&2; exit 1 ;; esac
immutable_image="$registry/$ECR_REPO@$digest"

previous=$(aws ecs describe-services --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE" \
    --query 'services[0].taskDefinition' --output text)
aws ecs describe-services --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE" \
    --query 'services[0].networkConfiguration' --output json >"$work_dir/network.json"
aws ecs describe-task-definition --task-definition "$previous" \
    --query taskDefinition --output json >"$work_dir/current.json"

python3 ecs/render_task_def.py "$work_dir/current.json" "$immutable_image" "$work_dir/app.json"
python3 ecs/render_task_def.py "$work_dir/current.json" "$immutable_image" "$work_dir/migration.json" \
    --migration-secret-arn "$ECS_MIGRATION_DATABASE_SECRET_ARN"

migration_definition=$(aws ecs register-task-definition --cli-input-json "file://$work_dir/migration.json" \
    --query taskDefinition.taskDefinitionArn --output text)
task=$(aws ecs run-task --cluster "$ECS_CLUSTER" --task-definition "$migration_definition" \
    --launch-type FARGATE --count 1 --network-configuration "file://$work_dir/network.json" \
    --query 'tasks[0].taskArn' --output text)
case "$task" in arn:*) ;; *) echo "ECS did not launch a migration task." >&2; exit 1 ;; esac
echo "Waiting for migration task $task"
aws ecs wait tasks-stopped --cluster "$ECS_CLUSTER" --tasks "$task"
exit_code=$(aws ecs describe-tasks --cluster "$ECS_CLUSTER" --tasks "$task" \
    --query "tasks[0].containers[?name=='order-inventory-system'].exitCode | [0]" --output text)
if [ "$exit_code" != 0 ]; then
    echo "Migration task exit code $exit_code. Inspect CloudWatch logs. The service revision is unchanged." >&2
    exit 1
fi

desired=$(aws ecs register-task-definition --cli-input-json "file://$work_dir/app.json" \
    --query taskDefinition.taskDefinitionArn --output text)
echo "Updating ECS from $previous to $desired"
aws ecs update-service --cluster "$ECS_CLUSTER" --service "$ECS_SERVICE" --task-definition "$desired" \
    --deployment-configuration 'deploymentCircuitBreaker={enable=true,rollback=true}' \
    --query service.serviceArn --output text
aws ecs wait services-stable --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE"
actual=$(aws ecs describe-services --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE" \
    --query 'services[0].taskDefinition' --output text)
if [ "$actual" != "$desired" ]; then
    echo "ECS stabilized on $actual instead of $desired. Previous revision was $previous." >&2
    exit 1
fi
