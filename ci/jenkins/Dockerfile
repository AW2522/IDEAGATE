# Jenkins controller for IdeaGate: pinned LTS + the tools the pipeline calls
# (docker CLI, kubectl, git, python3 for the smoke tests) + plugins + Configuration as Code.
FROM jenkins/jenkins:2.580.3-lts-jdk21

USER root
# Must match the cluster's minor version (minikube profile `ideagate` runs v1.37.0).
ARG KUBECTL_VERSION=v1.37.0
RUN apt-get update \
 && apt-get install -y --no-install-recommends docker-cli docker-buildx python3 curl ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && curl --proto =https --tlsv1.2 -fsSLo /usr/local/bin/kubectl \
      "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
 && curl --proto =https --tlsv1.2 -fsSLo /tmp/kubectl.sha256 \
      "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl.sha256" \
 && echo "$(cat /tmp/kubectl.sha256)  /usr/local/bin/kubectl" | sha256sum -c - \
 && chmod 0755 /usr/local/bin/kubectl \
 && rm /tmp/kubectl.sha256
# BuildKit (the buildx plugin above): the model image's Dockerfile uses `ADD --checksum --chmod`,
# which the legacy builder rejects.
ENV DOCKER_BUILDKIT=1
USER jenkins

# Plugins: exactly the versions in plugins.lock (made by lock_plugins.py), each checked against
# its SHA-256. PLUGIN_MIRROR can point at any Jenkins mirror with the same /plugins/ layout.
ARG PLUGIN_MIRROR=https://updates.jenkins.io/download
COPY --chown=jenkins:jenkins plugins.lock /tmp/plugins.lock
RUN set -eu; mkdir -p /usr/share/jenkins/ref/plugins; cd /usr/share/jenkins/ref/plugins; \
    grep -v '^#' /tmp/plugins.lock | while read -r name version sha; do \
      curl --proto =https --tlsv1.2 -fsSL --retry 5 --retry-all-errors -o "$name.jpi" \
        "$PLUGIN_MIRROR/plugins/$name/$version/$name.hpi"; \
      echo "$sha  $name.jpi" | sha256sum -c --quiet -; \
    done; \
    ls | wc -l
# Owned by root and read-only: Jenkins reads its configuration but cannot rewrite it.
COPY --chmod=0444 casc.yaml /usr/share/jenkins/casc.yaml
