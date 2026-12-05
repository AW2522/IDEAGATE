// IdeaGate delivery pipeline (runs in the Jenkins container from ci/jenkins/).
// checkout -> build images tagged by commit SHA -> push to the registry -> load into the
// cluster -> deploy -> smoke test (rolled back if it fails) -> nightly evaluation.
// Any failing stage stops the pipeline.
// GitHub Actions (.github/workflows/pr-checks.yml) does lint, types, tests and image scans on
// every pull request; this pipeline delivers what was merged.
pipeline {
  agent any

  options {
    timestamps()
    disableConcurrentBuilds()
    timeout(time: 45, unit: 'MINUTES')
    buildDiscarder(logRotator(numToKeepStr: '20'))
  }

  environment {
    // The registry container from ci/jenkins/docker-compose.yml. The name is resolved by the
    // host's Docker daemon, which allows plain HTTP for localhost registries.
    REGISTRY = 'localhost:5001'
    // Container name of the minikube node (profile `ideagate`).
    CLUSTER_NODE = 'ideagate'
    KUBE_CONTEXT = 'ideagate'
    SERVICES = 'verdict profiles traces tools scouts kb analyst model scorers critic generator orchestrator gateway ui'
    // Every image the pipeline builds: the services plus the evaluation Job's image.
    IMAGES = "${SERVICES} eval"
  }

  stages {
    stage('Checkout') {
      steps {
        checkout scm
        script {
          env.TAG = sh(script: 'git rev-parse --short=7 HEAD', returnStdout: true).trim()
          currentBuild.displayName = "#${env.BUILD_NUMBER} ${env.TAG}"
        }
      }
    }

    stage('Build images') {
      steps {
        // One at a time: the laptop's Docker VM has little memory.
        sh '''
          set -eu
          for s in $IMAGES; do
            echo "== building ideagate-$s:$TAG"
            file="services/$s/Dockerfile"; [ "$s" = eval ] && file=eval/Dockerfile
            docker build -q -f "$file" -t "ideagate-$s:$TAG" .
          done
        '''
      }
    }

    stage('Push to registry') {
      steps {
        sh '''
          set -eu
          for s in $IMAGES; do
            docker tag "ideagate-$s:$TAG" "$REGISTRY/ideagate-$s:$TAG"
            docker push -q "$REGISTRY/ideagate-$s:$TAG"
          done
        '''
      }
    }

    stage('Load into cluster') {
      steps {
        // Same as `minikube image load`: stream each image into the node's containerd store.
        sh '''
          set -eu
          for s in $IMAGES; do
            docker save "ideagate-$s:$TAG" \
              | docker exec -i "$CLUSTER_NODE" ctr -n k8s.io images import - >/dev/null
            echo "   loaded ideagate-$s:$TAG"
          done
        '''
      }
    }

    stage('Deploy') {
      steps {
        sh 'SKIP_BUILD=1 bash scripts/k8s_deploy.sh'
      }
    }

    stage('Smoke test') {
      steps {
        sh 'bash scripts/k8s_smoke.sh'
      }
      post {
        // A release that fails its smoke test does not stay: go back to the previous one.
        failure {
          sh '''
            for s in $SERVICES; do
              kubectl --context "$KUBE_CONTEXT" -n idea-validator rollout undo "deploy/$s" || true
            done
          '''
        }
      }
    }

    stage('Nightly evaluation') {
      // Only the nightly timer build runs the full evaluation (Project Guide 8.2):
      // the retrieval quality gate as a Kubernetes Job, compared with the stored baseline.
      when { triggeredBy 'TimerTrigger' }
      steps {
        sh 'bash scripts/k8s_eval.sh'
      }
    }
  }

  post {
    success { echo "Deployed and smoke-tested ${env.TAG}" }
    failure { echo "Pipeline failed: ${env.TAG ?: 'no commit'} was not delivered" }
    always {
      // Free disk: the images stay in the registry and in the cluster.
      sh '''
        for s in $IMAGES; do
          docker rmi "$REGISTRY/ideagate-$s:${TAG:-none}" >/dev/null 2>&1 || true
        done
      '''
    }
  }
}
