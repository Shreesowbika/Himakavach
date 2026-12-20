# Deploy the HIMAKAVACH pilot

These are manual deployment instructions for a fresh synthetic pilot in **us-east-1**. The application and ZIPs have been exercised locally. No account, deployed resources or working cloud integrations are implied. Use a dedicated sandbox and synthetic recipients. IAM creation, logging, storage and service calls require AWS permissions and can incur charges.

Use the AWS CLI v2 with Bash and `jq` (for example AWS CloudShell). Work from the repository root. Commands below assume one shell session. The console alternative for each phase is included. Do not publish signed links, Lambda environment settings, private table items, execution inputs or recording data.

## 1. Prepare

Run the tests and packaging instructions in the [project README](../README.md). If using CloudShell, transfer the `aws/` directory and the generated `.build/lambda.zip` there. Keep the web build on your development machine. Select **N. Virginia** in the AWS console.

```bash
export AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
aws sts get-caller-identity
acct=$(aws sts get-caller-identity --query Account --output text)
fn="arn:aws:lambda:us-east-1:$acct:function:himakavach"
machine="arn:aws:states:us-east-1:$acct:stateMachine:himakavach"
bucket="himakavach-audio-$acct"
dlq="arn:aws:sqs:us-east-1:$acct:himakavach-failures"
mkdir -p .build
umask 077
```

In IAM, check the deployment identity can create the resources below and pass the two execution roles. Check account service quotas. Before enabling extraction, run a synthetic [Nova Micro](https://docs.aws.amazon.com/nova/latest/userguide/what-is-nova.html) probe.

```bash
model=''
aws bedrock-runtime converse --model-id amazon.nova-micro-v1:0 \
  --messages '[{"role":"user","content":[{"text":"Return only the word ready"}]}]' \
  --inference-config '{"maxTokens":12,"temperature":0}' && model=amazon.nova-micro-v1:0
```

Leave `model` empty if the service or direct model is unavailable. This uses the keyword path. Repeat a typed check-in after deployment to check the Lambda role itself.

## 2. Create storage, topics and logs

In DynamoDB create two on-demand tables with string partition key `id` and no sort key. Set TTL on `ttl` for both. In SNS use four Standard topics, one per demo audience. For a walkthrough use only authorized test inboxes, and confirm any subscriptions. A topic is shared across all synthetic households for that role. In SQS create a Standard failure queue and in CloudWatch create the function log group.

```bash
for t in himakavach-triage himakavach-private; do
  aws dynamodb create-table --table-name "$t" --billing-mode PAY_PER_REQUEST \
    --attribute-definitions AttributeName=id,AttributeType=S --key-schema AttributeName=id,KeyType=HASH
  aws dynamodb wait table-exists --table-name "$t"
  aws dynamodb update-time-to-live --table-name "$t" --time-to-live-specification Enabled=true,AttributeName=ttl
done
for audience in parent family backup ngo; do
  aws sns create-topic --name "himakavach-$audience"
done
aws sqs create-queue --queue-name himakavach-failures
aws logs create-log-group --log-group-name /aws/lambda/himakavach
aws logs put-retention-policy --log-group-name /aws/lambda/himakavach --retention-in-days 7
```

## 3. Roles, function and workflow

In IAM create `himakavach-lambda` trusted by Lambda with [this inline policy](lambda-policy.json) after replacing ACCOUNT_ID. Create `himakavach-states` trusted by Step Functions with permission to invoke this single function. The callback API requires the task token and uses a wildcard IAM resource. Keep execution history restricted to operators.

```bash
trust_role() {
  local role_name=$1
  local principal=$2
  aws iam create-role --role-name "$role_name" --assume-role-policy-document \
    "$(jq -nc --arg service "$principal" '{Version:"2012-10-17",Statement:[{Effect:"Allow",Principal:{Service:$service},Action:"sts:AssumeRole"}]}')"
}
trust_role himakavach-lambda lambda.amazonaws.com
trust_role himakavach-states states.amazonaws.com
sed "s/ACCOUNT_ID/$acct/g" aws/lambda-policy.json > .build/permissions.json
aws iam put-role-policy --role-name himakavach-lambda --policy-name Pilot \
  --policy-document file://.build/permissions.json
aws iam put-role-policy --role-name himakavach-states --policy-name InvokePilot \
  --policy-document "$(jq -nc --arg fn "$fn" '{Version:"2012-10-17",Statement:[{Effect:"Allow",Action:"lambda:InvokeFunction",Resource:$fn}]}')"
```

Upload `.build/lambda.zip` in the Lambda console. Choose Python 3.12, handler `backend.handler.handler`, 512 MB and timeout 180 seconds. Keep public internet egress for weather feeds. Use the SQS queue for failed asynchronous invokes. If IAM is still propagating, repeat the failed creation command when the roles are available.

```bash
aws lambda create-function --function-name himakavach --runtime python3.12 --memory-size 512 \
  --timeout 180 --handler backend.handler.handler --role "arn:aws:iam::$acct:role/himakavach-lambda" \
  --zip-file fileb://.build/lambda.zip --dead-letter-config "TargetArn=$dlq" --query FunctionArn
aws lambda wait function-active-v2 --function-name himakavach
sed 's|${FUNCTION_ARN}|'"$fn"'|g' aws/escalation.asl.json > .build/workflow.json
aws stepfunctions validate-state-machine-definition --type STANDARD --definition file://.build/workflow.json
```

Check for `OK` before proceeding. In Step Functions create a **Standard** state machine in Code mode using the rendered file and the states role. Each [callback wait](https://docs.aws.amazon.com/step-functions/latest/dg/connect-to-resource.html#connect-wait-token) has its own timeout and token.

```bash
aws stepfunctions create-state-machine --name himakavach --type STANDARD \
  --definition file://.build/workflow.json --role-arn "arn:aws:iam::$acct:role/himakavach-states"
```

## 4. HTTP API and Amplify

Use [HTTP API quick create](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop.html) with Lambda integration, payload format 2.0 and the default stage. The application validates the signed bearer on every API request. Only the API Gateway permission for POST /api/* is needed.

```bash
api_id=$(aws apigatewayv2 create-api --name himakavach --protocol-type HTTP --target "$fn" --query ApiId --output text)
api="https://$api_id.execute-api.us-east-1.amazonaws.com"
aws lambda add-permission --function-name himakavach --statement-id http-api \
  --action lambda:InvokeFunction --principal apigateway.amazonaws.com \
  --source-arn "arn:aws:execute-api:us-east-1:$acct:$api_id/*/POST/api/*"
echo "$api"
```

On the development machine, rerun `python package.py --api https://YOUR_API_ID.execute-api.us-east-1.amazonaws.com`. In Amplify Hosting choose **Create new app → Deploy without Git**. Name the app himakavach and branch demo. Upload `.build/web.zip` using [manual deployment](https://docs.aws.amazon.com/amplify/latest/userguide/manual-deploys.html). The ZIP has index.html at its root. Copy the HTTPS origin without a trailing slash. The bare site requires a signed link from step 6.

```bash
read -r -p "Amplify origin, no trailing slash: " site
aws apigatewayv2 update-api --api-id "$api_id" --cors-configuration \
  "$(jq -nc --arg origin "$site" '{AllowOrigins:[$origin],AllowMethods:["POST","OPTIONS"],AllowHeaders:["authorization","content-type"]}')"
audio=''
```

## 5. Optional voice input

Skip this section to keep typed input only. In S3 create a private, unversioned bucket in us-east-1, keep Block Public Access enabled, set the lifecycle and allow only the Amplify site to POST. Enable the Transcribe event rule in step 7. Use an HTTPS browser supporting WebM recording and allow microphone access only when testing voice.

```bash
aws s3api create-bucket --bucket "$bucket"
aws s3api put-public-access-block --bucket "$bucket" --public-access-block-configuration \
  'BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true'
aws s3api put-bucket-lifecycle-configuration --bucket "$bucket" --lifecycle-configuration file://aws/lifecycle.json
aws s3api put-bucket-cors --bucket "$bucket" --cors-configuration \
  "$(jq -nc --arg site "$site" '{CORSRules:[{AllowedMethods:["POST"],AllowedOrigins:[$site],AllowedHeaders:["*"]}]}')"
audio=$bucket
```

## 6. Configure and initialize

In Lambda → Configuration → Environment variables, enter the keys generated below. The secret is random and server-only. Store it securely if updating settings later. Replacing it invalidates existing links. The command generates a private file within the ignored build directory and limits display to the function name. Never commit that file or the bootstrap output.

```bash
openssl rand -hex 32 | jq -R --arg model "$model" --arg bucket "$audio" --arg site "$site" \
  --arg machine "$machine" --arg topic "arn:aws:sns:us-east-1:$acct:himakavach-" \
  '{Variables:{LINK_SECRET:.,MODEL_ID:$model,AUDIO_BUCKET:$bucket,SITE_URL:$site,
  TRIAGE_TABLE:"himakavach-triage",PRIVATE_TABLE:"himakavach-private",
  WORKFLOW_ARN:$machine,WAIT_SECONDS:"20",PARENT_TOPIC:($topic+"parent"),
  FAMILY_TOPIC:($topic+"family"),BACKUP_TOPIC:($topic+"backup"),NGO_TOPIC:($topic+"ngo")}}' > .build/env.json
aws lambda update-function-configuration --function-name himakavach \
  --environment file://.build/env.json --query FunctionName
aws lambda wait function-updated-v2 --function-name himakavach
aws lambda invoke --function-name himakavach --cli-binary-format raw-in-base64-out \
  --payload '{"op":"bootstrap"}' .build/access.json
aws lambda invoke --function-name himakavach --cli-binary-format raw-in-base64-out \
  --payload '{"op":"weather"}' .build/weather.json
```

Alternatively run the two payloads through the Lambda **Test** panel in order. Check for FunctionError and read the weather status in CloudWatch. Open the Amplify origin followed by `/` and the private `demoLink` from access.json. Reinvoke bootstrap to mint another 24-hour demo credential without overwriting the roster. Do not put that link in the public site or logs.

## 7. EventBridge and smoke checks

Use EventBridge scheduled rules with constant JSON inputs for the two timers. For Transcribe use an [event pattern](https://docs.aws.amazon.com/transcribe/latest/dg/monitoring-events.html) and pass the complete event. Each target invokes the same Lambda. The optional scheduled check-in sends a single message to each eligible synthetic household and can generate many messages on the parent topic. Use a test sink only. Enable the schedule after the typed walkthrough if you want the initial P4 view.

```bash
connect_rule() {
  local rule=$1
  local payload=$2
  aws lambda add-permission --function-name himakavach --statement-id "$rule" \
    --principal events.amazonaws.com --action lambda:InvokeFunction \
    --source-arn "arn:aws:events:us-east-1:$acct:rule/$rule"
  aws events put-targets --rule "$rule" --targets "$(jq -nc --arg fn "$fn" --arg payload "$payload" \
    '[{Id:"Pilot",Arn:$fn} + (if $payload=="" then {} else {Input:$payload} end)]')"
}
aws events put-rule --name himakavach-weather --schedule-expression 'rate(30 minutes)'
connect_rule himakavach-weather '{"op":"weather"}'
aws events put-rule --name himakavach-schedule --schedule-expression 'rate(1 minute)'
connect_rule himakavach-schedule '{"op":"schedule"}'
if [ -n "$audio" ]; then
  aws events put-rule --name himakavach-transcribe --event-pattern file://aws/transcribe-events.json
  connect_rule himakavach-transcribe ''
fi
```

Follow the [demo](../DEMO.md). Check the Lambda log group for source reachability, Step Functions for the actual execution graph, SNS delivery to test recipients, DynamoDB versions and the SQS failure queue. The scheduler checks expiration on its next run. A 20-second family wait is managed directly by Step Functions. If voice is enabled, verify both success and failure delete the input immediately and no output remains after processing. Review any orphaned files and Transcribe job metadata before further use.

For evidence capture only the graph, anonymized queue and feed status. Keep signed links, account identifiers, tokens, recordings, contact details and execution payloads out of screenshots. After the pilot disable the three rules, remove test subscriptions and review any resources still billing before removing a stack of demo resources manually.
