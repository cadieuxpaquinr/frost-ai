FROM nvcr.io/nvidia/tritonserver:26.05-py3
ARG MODEL
COPY ${MODEL}/config.pbtxt /models/${MODEL}/config.pbtxt
COPY ${MODEL}/1/model.pt /models/${MODEL}/1/model.pt
ENTRYPOINT ["tritonserver","--model-repository=/models","--strict-readiness=true","--allow-grpc=false"]
