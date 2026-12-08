/* eslint-disable */
import * as types from './graphql';
import type { TypedDocumentNode as DocumentNode } from '@graphql-typed-document-node/core';

/**
 * Map of all GraphQL operations in the project.
 *
 * This map has several performance disadvantages:
 * 1. It is not tree-shakeable, so it will include all operations in the project.
 * 2. It is not minifiable, so the string of a GraphQL query will be multiple times inside the bundle.
 * 3. It does not support dead code elimination, so it will add unused operations.
 *
 * Therefore it is highly recommended to use the babel or swc plugin for production.
 * Learn more about it here: https://the-guild.dev/graphql/codegen/plugins/presets/preset-client#reducing-bundle-size
 */
type Documents = {
    "\n  query AccountExport {\n    accountExport\n  }\n": typeof types.AccountExportDocument,
    "\n  subscription AiTaskUpdated($id: ID!) {\n    aiTaskUpdated(id: $id) {\n      id\n      taskType\n      status\n      result\n      input\n      pendingQuestions\n      errorMessage\n      acceptedAt\n      createdAt\n      job {\n        id\n      }\n    }\n  }\n": typeof types.AiTaskUpdatedDocument,
    "\n  subscription TaskOutcome {\n    aiTaskFinished {\n      cursor\n      outcome {\n        id\n        taskId\n        status\n        title\n        destination\n        completedAt\n      }\n    }\n  }\n": typeof types.TaskOutcomeDocument,
    "\n  query TaskOutcomes($after: String!, $through: String!) {\n    taskOutcomes(after: $after, through: $through) {\n      cursor\n      hasMore\n      outcomes {\n        id\n        taskId\n        status\n        title\n        destination\n        completedAt\n      }\n    }\n  }\n": typeof types.TaskOutcomesDocument,
    "\n  query Billing {\n    me { id billing { plan trialEndsAt currentPeriodEndsAt cancelAtPeriodEnd canManageBilling paymentFailed priceLabel } }\n  }\n": typeof types.BillingDocument,
    "\n  mutation StartBillingCheckout {\n    startBillingCheckout(input: {}) { url errors }\n  }\n": typeof types.StartBillingCheckoutDocument,
    "\n  mutation StartBillingPortal {\n    startBillingPortal(input: {}) { url errors }\n  }\n": typeof types.StartBillingPortalDocument,
    "\n  mutation DeleteExperience($id: ID!) {\n    deleteExperience(input: { id: $id }) {\n      errors\n    }\n  }\n": typeof types.DeleteExperienceDocument,
    "\n  mutation DeleteProject($id: ID!) {\n    deleteProject(input: { id: $id }) {\n      errors\n    }\n  }\n": typeof types.DeleteProjectDocument,
    "\n  mutation DeleteEducation($id: ID!) {\n    deleteEducation(input: { id: $id }) {\n      errors\n    }\n  }\n": typeof types.DeleteEducationDocument,
    "\n  mutation DeleteSkill($id: ID!) {\n    deleteSkill(input: { id: $id }) {\n      errors\n    }\n  }\n": typeof types.DeleteSkillDocument,
    "\n  mutation DeleteCareerContext($id: ID!) {\n    deleteCareerContext(input: { id: $id }) {\n      errors\n    }\n  }\n": typeof types.DeleteCareerContextDocument,
    "\n  mutation ClearCareerLibrary {\n    clearCareerLibrary(input: {}) {\n      errors\n    }\n  }\n": typeof types.ClearCareerLibraryDocument,
    "\n  mutation MergeExperiences($targetId: ID!, $sourceId: ID!) {\n    mergeExperiences(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n": typeof types.MergeExperiencesDocument,
    "\n  mutation MergeProjects($targetId: ID!, $sourceId: ID!) {\n    mergeProjects(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n": typeof types.MergeProjectsDocument,
    "\n  mutation MergeEducations($targetId: ID!, $sourceId: ID!) {\n    mergeEducations(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n": typeof types.MergeEducationsDocument,
    "\n  mutation DeleteCertification($id: ID!) {\n    deleteCertification(input: { id: $id }) {\n      errors\n    }\n  }\n": typeof types.DeleteCertificationDocument,
    "\n  mutation MergeCertifications($targetId: ID!, $sourceId: ID!) {\n    mergeCertifications(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n": typeof types.MergeCertificationsDocument,
    "\n  query CareerLibrary {\n    me {\n      id\n      name\n      contactEmail\n      phone\n      location\n      links {\n        label\n        url\n      }\n      summary\n      includeSummary\n    }\n    experiences {\n      id\n      company\n      title\n      location\n      startDate\n      endDate\n      description\n      highlights {\n        id\n        content\n        position\n      }\n    }\n    projects {\n      id\n      name\n      role\n      url\n      startDate\n      endDate\n      ongoing\n      description\n    }\n    educations {\n      id\n      institution\n      degree\n      fieldOfStudy\n      startDate\n      endDate\n      ongoing\n      description\n    }\n    certifications {\n      id\n      name\n      issuer\n      issuedDate\n      issuedDatePrecision\n      expiryDate\n      expiryDatePrecision\n      credentialId\n      credentialUrl\n      description\n    }\n    skills {\n      id\n      name\n      category\n      position\n    }\n    careerContexts {\n      id\n      requirement\n      response\n    }\n  }\n": typeof types.CareerLibraryDocument,
    "\n  mutation ReorderSkills($orderedIds: [ID!]!) {\n    reorderSkills(input: { orderedIds: $orderedIds }) {\n      errors\n    }\n  }\n": typeof types.ReorderSkillsDocument,
    "\n  mutation MoveExperienceHighlight($highlightId: ID!, $experienceId: ID!, $position: Int!) {\n    moveExperienceHighlight(input: { highlightId: $highlightId, experienceId: $experienceId, position: $position }) {\n      experience {\n        id\n        highlights {\n          id\n          content\n          position\n        }\n      }\n      sourceExperience {\n        id\n        highlights {\n          id\n          content\n          position\n        }\n      }\n      errors\n    }\n  }\n": typeof types.MoveExperienceHighlightDocument,
    "\n  mutation UpdateProfile($attributes: ProfileAttributesInput!) {\n    updateProfile(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.UpdateProfileDocument,
    "\n  mutation CreateExperience($attributes: ExperienceAttributesInput!, $highlights: [String!]) {\n    createExperience(input: { attributes: $attributes, highlights: $highlights }) {\n      errors\n    }\n  }\n": typeof types.CreateExperienceDocument,
    "\n  mutation UpdateExperience($id: ID!, $attributes: ExperienceAttributesInput!, $highlights: [String!]) {\n    updateExperience(input: { id: $id, attributes: $attributes, highlights: $highlights }) {\n      errors\n    }\n  }\n": typeof types.UpdateExperienceDocument,
    "\n  mutation CreateProject($attributes: ProjectAttributesInput!) {\n    createProject(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.CreateProjectDocument,
    "\n  mutation UpdateProject($id: ID!, $attributes: ProjectAttributesInput!) {\n    updateProject(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.UpdateProjectDocument,
    "\n  mutation CreateEducation($attributes: EducationAttributesInput!) {\n    createEducation(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.CreateEducationDocument,
    "\n  mutation UpdateEducation($id: ID!, $attributes: EducationAttributesInput!) {\n    updateEducation(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.UpdateEducationDocument,
    "\n  mutation CreateSkill($attributes: SkillAttributesInput!) {\n    createSkill(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.CreateSkillDocument,
    "\n  mutation UpdateSkill($id: ID!, $attributes: SkillAttributesInput!) {\n    updateSkill(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.UpdateSkillDocument,
    "\n  mutation CreateCareerContext($attributes: CareerContextAttributesInput!) {\n    createCareerContext(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.CreateCareerContextDocument,
    "\n  mutation UpdateCareerContext($id: ID!, $attributes: CareerContextAttributesInput!) {\n    updateCareerContext(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.UpdateCareerContextDocument,
    "\n  mutation CreateCertification($attributes: CertificationAttributesInput!) {\n    createCertification(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.CreateCertificationDocument,
    "\n  mutation UpdateCertification($id: ID!, $attributes: CertificationAttributesInput!) {\n    updateCertification(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.UpdateCertificationDocument,
    "\n  query LibraryEdit($kind: String!, $recordId: ID!) {\n    libraryEdit(kind: $kind, recordId: $recordId) {\n      stale\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n    }\n  }\n": typeof types.LibraryEditDocument,
    "\n  mutation StartLibraryEdit($kind: String, $recordId: ID, $feedback: String!, $previousTaskId: ID, $skip: Boolean!) {\n    startLibraryEdit(input: {kind: $kind, recordId: $recordId, feedback: $feedback, previousTaskId: $previousTaskId, skip: $skip}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n": typeof types.StartLibraryEditDocument,
    "\n  mutation AcceptLibraryEdit($aiTaskId: ID!) {\n    acceptLibraryEdit(input: {aiTaskId: $aiTaskId}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n    }\n  }\n": typeof types.AcceptLibraryEditDocument,
    "\n  mutation DiscardLibraryEdit($aiTaskId: ID!) {\n    discardLibraryEdit(input: {aiTaskId: $aiTaskId}) { aiTask { id status } errors }\n  }\n": typeof types.DiscardLibraryEditDocument,
    "\n  mutation AnswerLibraryReview($reviewTaskId: ID!, $kind: String!, $recordId: ID!, $answers: [LibraryReviewAnswerInput!]!) {\n    answerLibraryReview(input: {reviewTaskId: $reviewTaskId, kind: $kind, recordId: $recordId, answers: $answers}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n": typeof types.AnswerLibraryReviewDocument,
    "\n  query LibraryReview($section: String!) {\n    libraryReview(section: $section) {\n      aiTask { id status errorMessage }\n      assessments { kind recordId field color reason question questions reviewTaskId stale }\n    }\n  }\n": typeof types.LibraryReviewDocument,
    "\n  mutation ReviewLibrarySection($section: String!) {\n    reviewLibrarySection(input: { section: $section }) {\n      aiTask { id status errorMessage }\n      errors\n      errorCode\n\n    }\n  }\n": typeof types.ReviewLibrarySectionDocument,
    "\n  mutation DismissLibraryReview($reviewTaskId: ID!, $kind: String!, $recordId: ID!, $scope: String!) {\n    dismissLibraryReview(input: { reviewTaskId: $reviewTaskId, kind: $kind, recordId: $recordId, scope: $scope }) {\n      errors\n    }\n  }\n": typeof types.DismissLibraryReviewDocument,
    "\n  query ChatWorkspace($cursor: String) {\n    chatSettings { maxInputCharacters summarizeEveryUserMessages }\n    chatConversations(cursor: $cursor) {\n      conversations { id title createdAt updatedAt }\n      nextCursor errors\n    }\n  }\n": typeof types.ChatWorkspaceDocument,
    "\n  query ChatConversation($id: ID!, $cursor: String) {\n    chatConversation(id: $id) {\n      id title createdAt updatedAt\n      messages(cursor: $cursor) {\n        messages { id role content position createdAt thumbsDown thumbsUp }\n        nextCursor errors\n      }\n    }\n  }\n": typeof types.ChatConversationDocument,
    "\n  mutation CreateChatConversation {\n    createChatConversation(input: {}) {\n      conversation { id title createdAt updatedAt }\n      errors\n    }\n  }\n": typeof types.CreateChatConversationDocument,
    "\n  mutation SetChatMessageFeedback($conversationId: ID!, $messageId: ID!, $thumbsDown: Boolean, $thumbsUp: Boolean) {\n    setChatMessageFeedback(input: { conversationId: $conversationId, messageId: $messageId, thumbsDown: $thumbsDown, thumbsUp: $thumbsUp }) {\n      message { id thumbsDown thumbsUp }\n      errors\n    }\n  }\n": typeof types.SetChatMessageFeedbackDocument,
    "\n  query ChatOperation($id: ID!) {\n    chatConversation(id: $id) {\n      id\n      latestOperation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n    }\n  }\n": typeof types.ChatOperationDocument,
    "\n  subscription ChatConversationUpdated($id: ID!) {\n    chatConversationUpdated(id: $id) {\n      id\n      latestOperation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n    }\n  }\n": typeof types.ChatConversationUpdatedDocument,
    "\n  mutation SendChatMessage($input: SendMessageInput!) {\n    sendChatMessage(input: $input) {\n      operation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n      errors\n      errorCode\n\n    }\n  }\n": typeof types.SendChatMessageDocument,
    "\n  mutation RetryChatMessage($input: RetryMessageInput!) {\n    retryChatMessage(input: $input) {\n      operation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n      errors\n      errorCode\n\n    }\n  }\n": typeof types.RetryChatMessageDocument,
    "\n  mutation AuthorizeChatOutput($input: AuthorizeAiExecutionStreamInput!) {\n    authorizeAiExecutionStream(input: $input) { token expiresAt errors }\n  }\n": typeof types.AuthorizeChatOutputDocument,
    "\n  mutation JoinDemoGuide {\n    joinDemoGuide(input: {}) { livekitUrl token connectionId errors errorCode }\n  }\n": typeof types.JoinDemoGuideDocument,
    "\n  mutation EndDemoGuide($connectionId: ID!) {\n    endDemoGuide(input: {connectionId: $connectionId}) { errors errorCode }\n  }\n": typeof types.EndDemoGuideDocument,
    "\n  mutation AnalyzeJobGaps($jobId: ID!) {\n    analyzeJobGaps(input: { jobId: $jobId }) {\n      aiTask {\n        id\n        status\n        result\n        errorMessage\n        createdAt\n      }\n      errors\n      errorCode\n    }\n  }\n": typeof types.AnalyzeJobGapsDocument,
    "\n  mutation SaveGapResponse($jobId: ID!, $requirement: String!, $body: String!, $addToLibrary: Boolean!) {\n    saveGapResponse(input: { jobId: $jobId, requirement: $requirement, body: $body, addToLibrary: $addToLibrary }) {\n      jobGapResponse {\n        id\n        requirement\n        body\n        careerContext {\n          id\n        }\n      }\n      errors\n    }\n  }\n": typeof types.SaveGapResponseDocument,
    "\n  mutation SetGapDismissal($jobId: ID!, $requirement: String!, $dismissed: Boolean!) {\n    setGapDismissal(input: { jobId: $jobId, requirement: $requirement, dismissed: $dismissed }) {\n      job {\n        id\n        dismissedRequirements\n      }\n      errors\n    }\n  }\n": typeof types.SetGapDismissalDocument,
    "\n  query JobPipeline {\n    jobPipeline {\n      nextStep\n      job {\n        id\n        title\n        company\n        location\n        stage\n        createdAt\n        appliedAt\n      }\n    }\n  }\n": typeof types.JobPipelineDocument,
    "\n  query RunningAiTasks {\n    runningAiTasks {\n      id\n      label\n      destination\n    }\n  }\n": typeof types.RunningAiTasksDocument,
    "\n  query InterviewQuestionBank {\n    interviewQuestions {\n      id position retiredAt questionText answerText answerFormat answerDrafts memoryAnchor feedback feedbackOutdated answered progress\n      latestTask { id status taskType }\n      questionSet { id number setType createdAt }\n    }\n  }\n": typeof types.InterviewQuestionBankDocument,
    "\n  query InterviewSets {\n    interviewQuestionSets {\n      id number setType createdAt\n      latestTask { id status errorMessage }\n      questions { id answerText }\n    }\n  }\n": typeof types.InterviewSetsDocument,
    "\n  query InterviewSet($id: ID!) {\n    interviewQuestionSet(id: $id) {\n      id number setType origin createdAt\n      latestTask { id status errorMessage result }\n      questions { id avoided position questionText answerText answerFormat answerDrafts memoryAnchor answerRevision questionRevision feedback feedbackQuestionRevision feedbackAnswerRevision feedbackOutdated answered progress latestTask { id status taskType errorMessage } }\n    }\n  }\n": typeof types.InterviewSetDocument,
    "\n  mutation GenerateInterviewSet($setType: InterviewQuestionSetTypeEnum!) {\n    generateInterviewQuestionSet(input: { setType: $setType }) {\n      errors\n      errorCode\n      aiTask { id input }\n    }\n  }\n": typeof types.GenerateInterviewSetDocument,
    "\n  mutation DeleteInterviewSet($id: ID!) {\n    deleteInterviewQuestionSet(input: { id: $id }) { errors }\n  }\n": typeof types.DeleteInterviewSetDocument,
    "\n  mutation SaveInterviewAnswer($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    saveInterviewAnswer(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors question { id answerText answerFormat answerDrafts memoryAnchor answerRevision feedbackOutdated answered progress }\n    }\n  }\n": typeof types.SaveInterviewAnswerDocument,
    "\n  mutation RequestInterviewFeedback($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    requestInterviewAnswerFeedback(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n": typeof types.RequestInterviewFeedbackDocument,
    "\n  mutation RegenerateInterviewQuestion($questionSetId: ID!, $questionId: ID!, $confirmed: Boolean!) {\n    regenerateInterviewQuestion(input: { questionSetId: $questionSetId, questionId: $questionId, confirmed: $confirmed }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n": typeof types.RegenerateInterviewQuestionDocument,
    "\n  mutation AvoidInterviewQuestion($questionSetId: ID!, $questionId: ID!, $expectedRevision: Int!) {\n    avoidInterviewQuestion(input: {questionSetId: $questionSetId, questionId: $questionId, expectedRevision: $expectedRevision}) {\n      saved errors\n    }\n  }\n": typeof types.AvoidInterviewQuestionDocument,
    "\n  mutation DeleteInterviewQuestion($questionSetId: ID!, $questionId: ID!) {\n    deleteInterviewQuestion(input: { questionSetId: $questionSetId, questionId: $questionId }) { errors }\n  }\n": typeof types.DeleteInterviewQuestionDocument,
    "\n  mutation CreateCustomInterviewQuestion($setType: InterviewQuestionSetTypeEnum!, $questionText: String!, $answerText: String!) {\n    createCustomInterviewQuestion(input: { setType: $setType, questionText: $questionText, answerText: $answerText }) {\n      errors questionSet { id }\n    }\n  }\n": typeof types.CreateCustomInterviewQuestionDocument,
    "\n  mutation GenerateInterviewMemoryAnchor($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    generateInterviewMemoryAnchor(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n": typeof types.GenerateInterviewMemoryAnchorDocument,
    "\n  fragment InterviewSnapshot on InterviewSession {\n    id status interviewType conversationMode executionMode speechPlaybackMode preparedRole revision answerCap currentQuestionPosition expiresAt\n    feedback { id status content attemptCount aiTaskId deadline }\n    review { operationId answerMessageId promptMessageId coaching }\n    setup { questionCount questionFormat difficulty interviewer focusAreas }\n    jobContext { id title company description requirements responsibilities niceToHaves }\n    questions { id content questionType position acceptedAnswerCount skipped liveFeedback }\n    messages { id questionId kind position content avoided acknowledgement spokenContent coaching careerReferences { id status canRetry attemptCount aiTaskId deadline references { sourceType sourceId title body } } clarification { id status explanation attemptCount aiTaskId deadline } }\n    operations { id questionId messageId kind status failureCode checkpoint submissionKey canRetry reviewTranscript expectedRevision }\n  }\n": typeof types.InterviewSnapshotFragmentDoc,
    "\n  query InterviewSession($id: ID!) { interviewSession(id: $id) { ...InterviewSnapshot } }\n": typeof types.InterviewSessionDocument,
    "\n  subscription InterviewSessionUpdated($id: ID!) { interviewSessionUpdated(id: $id) { ...InterviewSnapshot } }\n": typeof types.InterviewSessionUpdatedDocument,
    "\n  mutation StartInterview($careerFocus: String, $setup: InterviewSetupInput, $jobId: ID, $conversationMode: ConversationModeEnum) { startInterview(input: {careerFocus: $careerFocus, setup: $setup, jobId: $jobId, conversationMode: $conversationMode}) { interview { ...InterviewSnapshot } errors errorCode } }\n": typeof types.StartInterviewDocument,
    "\n  mutation StartInterviewFrom($fromInterviewId: ID!) { startInterview(input: {fromInterviewId: $fromInterviewId}) { interview { ...InterviewSnapshot } errors errorCode } }\n": typeof types.StartInterviewFromDocument,
    "\n  mutation AuthorizeInterviewRecording($input: AuthorizeInterviewRecordingInput!) {\n    authorizeInterviewRecording(input: $input) { upload { mediaId uploadUrl headers expiresIn } errors }\n  }\n": typeof types.AuthorizeInterviewRecordingDocument,
    "\n  mutation RegisterInterviewRecording($input: RegisterInterviewRecordingInput!) {\n    registerInterviewRecording(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n": typeof types.RegisterInterviewRecordingDocument,
    "\n  mutation SubmitInterviewTurn($input: SubmitInterviewTurnInput!) {\n    submitInterviewTurn(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n": typeof types.SubmitInterviewTurnDocument,
    "\n  mutation RetryInterviewOperation($input: RetryInterviewOperationInput!) {\n    retryInterviewOperation(input: $input) { interview { ...InterviewSnapshot } errors errorCode }\n  }\n": typeof types.RetryInterviewOperationDocument,
    "\n  mutation InterviewPlayback($input: InterviewPlaybackInput!) {\n    interviewPlayback(input: $input) { playback { playbackUrl expiresIn contentType } errors }\n  }\n": typeof types.InterviewPlaybackDocument,
    "\n  mutation BeginInterview($interviewId: ID!) {\n    beginInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors }\n  }\n": typeof types.BeginInterviewDocument,
    "\n  mutation JoinLiveInterview($interviewId: ID!) {\n    joinLiveInterview(input: {interviewId: $interviewId}) { url token roomName expiresAt interview { ...InterviewSnapshot } errors errorCode }\n  }\n": typeof types.JoinLiveInterviewDocument,
    "\n  query LiveInterviewAllowance { me { id liveInterviewRefusal } }\n": typeof types.LiveInterviewAllowanceDocument,
    "\n  mutation EndLiveInterview($interviewId: ID!) {\n    endLiveInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors errorCode }\n  }\n": typeof types.EndLiveInterviewDocument,
    "\n  mutation AbandonInterview($interviewId: ID!) {\n    abandonInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors }\n  }\n": typeof types.AbandonInterviewDocument,
    "\n  query RecentInterviewSessions {\n    recentInterviewSessions { id status createdAt currentQuestionPosition questions { id } jobContext { id title company } }\n  }\n": typeof types.RecentInterviewSessionsDocument,
    "\n  mutation StartRecordedTranscription($input: StartRecordedTranscriptionInput!) {\n    startRecordedTranscription(input: $input) { operationId interview { ...InterviewSnapshot } errors errorCode }\n  }\n": typeof types.StartRecordedTranscriptionDocument,
    "\n  mutation CancelRecordedTranscription($input: CancelRecordedTranscriptionInput!) {\n    cancelRecordedTranscription(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n": typeof types.CancelRecordedTranscriptionDocument,
    "\n  mutation RequestInterviewClarification($input: RequestInterviewClarificationInput!) {\n    requestInterviewClarification(input: $input) {\n      clarification { id status explanation attemptCount aiTaskId deadline }\n      errors\n      errorCode\n    }\n  }\n": typeof types.RequestInterviewClarificationDocument,
    "\n  mutation SkipInterviewQuestion($input: SkipInterviewQuestionInput!) {\n    skipInterviewQuestion(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n": typeof types.SkipInterviewQuestionDocument,
    "\n  mutation AvoidInterviewPrompt($interviewId: ID!, $messageId: ID!) {\n    avoidInterviewPrompt(input: {interviewId: $interviewId, messageId: $messageId}) { saved errors errorCode }\n  }\n": typeof types.AvoidInterviewPromptDocument,
    "\n  mutation RequestInterviewReferences($input: RequestInterviewReferencesInput!) {\n    requestInterviewReferences(input: $input) {\n      careerReferences { id status canRetry attemptCount aiTaskId deadline references { sourceType sourceId title body } }\n      errors\n      errorCode\n    }\n  }\n": typeof types.RequestInterviewReferencesDocument,
    "\n  mutation RequestInterviewSessionFeedback($input: RequestInterviewSessionFeedbackInput!) {\n    requestInterviewSessionFeedback(input: $input) {\n      feedback { id status content attemptCount aiTaskId deadline }\n      errors\n      errorCode\n    }\n  }\n": typeof types.RequestInterviewSessionFeedbackDocument,
    "\n  mutation AuthorizeInterviewOutput($input: AuthorizeAiExecutionStreamInput!) {\n    authorizeAiExecutionStream(input: $input) { token expiresAt errors }\n  }\n": typeof types.AuthorizeInterviewOutputDocument,
    "\n  mutation ContinueInterview($interviewId: ID!, $operationId: ID!, $expectedRevision: Int!) {\n    continueInterview(input: {interviewId: $interviewId, operationId: $operationId, expectedRevision: $expectedRevision}) { interview { ...InterviewSnapshot } errors }\n  }\n": typeof types.ContinueInterviewDocument,
    "fragment SavedInterviewRevision on InterviewSession { revision }": typeof types.SavedInterviewRevisionFragmentDoc,
    "\n  mutation AuthorizeInterviewTranscription($input: AuthorizeInterviewTranscriptionInput!) {\n    authorizeInterviewTranscription(input: $input) { captureId token errors errorCode }\n  }\n": typeof types.AuthorizeInterviewTranscriptionDocument,
    "\n  query JobBoardSearch($keyword: String!, $remoteOnly: Boolean!, $cursor: String, $experienceLevels: [JobBoardExperienceLevel!]!, $filters: JobBoardFiltersInput) {\n    jobBoardSearch(keyword: $keyword, remoteOnly: $remoteOnly, cursor: $cursor, experienceLevels: $experienceLevels, filters: $filters) {\n      listings {\n        id\n        title\n        company\n        location\n        description\n        applicationUrl\n        remoteType\n        published\n        employmentType\n        salaryText\n        salaryCurrency\n        hasRemote\n        savedJob { id }\n      }\n      nextCursor\n      retrievedAt\n      stale\n      errors\n    }\n  }\n": typeof types.JobBoardSearchDocument,
    "\n  mutation ImportJobBoardListing($listingId: ID!) {\n    importJobBoardListing(input: { listingId: $listingId }) {\n      job { id }\n      warnings\n      errors\n    }\n  }\n": typeof types.ImportJobBoardListingDocument,
    "\n  query JobBoardLocations($query: String!) {\n    jobBoardLocations(query: $query) {\n      locations { kind providerId label }\n      errors\n    }\n  }\n": typeof types.JobBoardLocationsDocument,
    "\n  query JobBoardSearchIdeas {\n    me { id jobTitleSuggestions }\n  }\n": typeof types.JobBoardSearchIdeasDocument,
    "\n  query Jobs {\n    jobs {\n      id\n      title\n      company\n      location\n      stage\n      url\n      createdAt\n    }\n  }\n": typeof types.JobsDocument,
    "\n  query Job($id: ID!) {\n    job(id: $id) {\n      id\n      title\n      company\n      location\n      stage\n      url\n      description\n      notes\n      appliedAt\n      requirements\n      responsibilities\n      niceToHaves\n      gapResponses {\n        id\n        requirement\n        body\n        careerContext {\n          id\n        }\n      }\n      dismissedRequirements\n      latestGapAnalysis {\n        id\n        status\n        result\n        errorMessage\n        createdAt\n      }\n      resume {\n        id\n      }\n    }\n  }\n": typeof types.JobDocument,
    "\n  mutation CreateJob($attributes: JobAttributesInput!) {\n    createJob(input: { attributes: $attributes }) {\n      job {\n        id\n      }\n      errors\n    }\n  }\n": typeof types.CreateJobDocument,
    "\n  mutation UpdateJob($id: ID!, $attributes: JobAttributesInput!) {\n    updateJob(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": typeof types.UpdateJobDocument,
    "\n  mutation MoveJobToStage($id: ID!, $stage: JobStageEnum!) {\n    moveJobToStage(input: { id: $id, stage: $stage }) {\n      errors\n    }\n  }\n": typeof types.MoveJobToStageDocument,
    "\n  mutation ArchiveJob($id: ID!) {\n    archiveJob(input: { id: $id }) {\n      errors\n    }\n  }\n": typeof types.ArchiveJobDocument,
    "\n  mutation ScrapeJob($url: String!) {\n    scrapeJob(input: { url: $url }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n": typeof types.ScrapeJobDocument,
    "\n  mutation ParseJobPosting($text: String!) {\n    parseJobPosting(input: { text: $text }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n": typeof types.ParseJobPostingDocument,
    "\n  query SkillMatches {\n    skills {\n      id\n      name\n      position\n    }\n  }\n": typeof types.SkillMatchesDocument,
    "\n  mutation ParseResume($file: Upload!) {\n    parseResume(input: { file: $file }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n": typeof types.ParseResumeDocument,
    "\n  mutation ImportParsedResume($aiTaskId: ID!, $parsedResume: JSON!) {\n    importParsedResume(input: { aiTaskId: $aiTaskId, parsedResume: $parsedResume }) {\n      aiTask {\n        id\n        acceptedAt\n        result\n      }\n      errors\n    }\n  }\n": typeof types.ImportParsedResumeDocument,
    "\n  query TailorJob($id: ID!) {\n    job(id: $id) {\n      id\n      title\n      company\n      resume {\n        id\n        title\n        includeSummary\n        sections {\n          id\n          sectionType\n          title\n          position\n          content\n        }\n      }\n      latestTailoring {\n        id\n        status\n        acceptedAt\n        result\n        input\n        errorMessage\n      }\n    }\n  }\n": typeof types.TailorJobDocument,
    "\n  mutation StartResumeTailoring($jobId: ID!) {\n    startResumeTailoring(input: { jobId: $jobId }) {\n      aiTask {\n        id\n        status\n        input\n      }\n      errors\n      errorCode\n\n    }\n  }\n": typeof types.StartResumeTailoringDocument,
    "\n  mutation SaveTailoredResume($aiTaskId: ID!, $sections: JSON, $includeSummary: Boolean) {\n    saveTailoredResume(input: { aiTaskId: $aiTaskId, sections: $sections, includeSummary: $includeSummary }) {\n      resume {\n        id\n        title\n      }\n      errors\n    }\n  }\n": typeof types.SaveTailoredResumeDocument,
    "\n  mutation UpdateResume($id: ID!, $sections: JSON!, $includeSummary: Boolean, $sectionOrder: [ID!]) {\n    updateResume(input: { id: $id, sections: $sections, includeSummary: $includeSummary, sectionOrder: $sectionOrder }) {\n      resume {\n        id\n        title\n        includeSummary\n        sections {\n          id\n          sectionType\n          title\n          position\n          content\n        }\n      }\n      errors\n    }\n  }\n": typeof types.UpdateResumeDocument,
    "\n  query DefaultSectionOrder {\n    me {\n      id\n      resumeSectionOrder\n    }\n  }\n": typeof types.DefaultSectionOrderDocument,
    "\n  mutation SaveDefaultSectionOrder($order: [ResumeSectionTypeEnum!]!) {\n    updateProfile(input: { attributes: { resumeSectionOrder: $order } }) {\n      user {\n        id\n        resumeSectionOrder\n      }\n      errors\n    }\n  }\n": typeof types.SaveDefaultSectionOrderDocument,
    "\n  mutation DeleteResume($id: ID!) {\n    deleteResume(input: { id: $id }) {\n      resume {\n        id\n      }\n      errors\n    }\n  }\n": typeof types.DeleteResumeDocument,
    "\n  query Resumes {\n    resumes {\n      id\n      title\n      updatedAt\n      job {\n        id\n        title\n        company\n      }\n    }\n  }\n": typeof types.ResumesDocument,
    "\n  query Resume($id: ID!) {\n    resume(id: $id) {\n      id\n      title\n      job {\n        id\n        title\n        company\n      }\n      includeSummary\n      sections {\n        id\n        sectionType\n        title\n        position\n        content\n      }\n    }\n  }\n": typeof types.ResumeDocument,
    "\n  mutation GenerateStudyGuide($jobId: ID!) {\n    generateStudyGuide(input: {jobId: $jobId}) {\n      aiTask { id status errorMessage createdAt studyGuideRetryAfterSeconds }\n      errors\n      errorCode\n\n    }\n  }\n": typeof types.GenerateStudyGuideDocument,
    "\n  query StudyQuestionCollection($jobId: ID!, $cursor: String) {\n    job(id: $jobId) {\n      id\n      studyGuideDescriptionFingerprint\n      studyQuestionBatches(cursor: $cursor) {\n        batches { id result sourceDescriptionFingerprint outOfDate }\n        endCursor totalQuestions errors\n      }\n      latestStudyGuideTask { id status errorMessage createdAt studyGuideRetryAfterSeconds }\n    }\n  }\n": typeof types.StudyQuestionCollectionDocument,
    "\n  query SummaryGeneration($targetKind: String!, $targetId: ID) {\n    summaryGeneration(targetKind: $targetKind, targetId: $targetId) {\n      stale\n      aiTask { id status result errorMessage acceptedAt }\n    }\n  }\n": typeof types.SummaryGenerationDocument,
    "\n  mutation StartSummaryGeneration($targetKind: String!, $targetId: ID) {\n    startSummaryGeneration(input: {targetKind: $targetKind, targetId: $targetId}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n": typeof types.StartSummaryGenerationDocument,
    "\n  mutation AcceptSummaryGeneration($aiTaskId: ID!, $text: String!) {\n    acceptSummaryGeneration(input: {aiTaskId: $aiTaskId, text: $text}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n    }\n  }\n": typeof types.AcceptSummaryGenerationDocument,
    "\n  mutation DiscardSummaryGeneration($aiTaskId: ID!) {\n    discardSummaryGeneration(input: {aiTaskId: $aiTaskId}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n    }\n  }\n": typeof types.DiscardSummaryGenerationDocument,
};
const documents: Documents = {
    "\n  query AccountExport {\n    accountExport\n  }\n": types.AccountExportDocument,
    "\n  subscription AiTaskUpdated($id: ID!) {\n    aiTaskUpdated(id: $id) {\n      id\n      taskType\n      status\n      result\n      input\n      pendingQuestions\n      errorMessage\n      acceptedAt\n      createdAt\n      job {\n        id\n      }\n    }\n  }\n": types.AiTaskUpdatedDocument,
    "\n  subscription TaskOutcome {\n    aiTaskFinished {\n      cursor\n      outcome {\n        id\n        taskId\n        status\n        title\n        destination\n        completedAt\n      }\n    }\n  }\n": types.TaskOutcomeDocument,
    "\n  query TaskOutcomes($after: String!, $through: String!) {\n    taskOutcomes(after: $after, through: $through) {\n      cursor\n      hasMore\n      outcomes {\n        id\n        taskId\n        status\n        title\n        destination\n        completedAt\n      }\n    }\n  }\n": types.TaskOutcomesDocument,
    "\n  query Billing {\n    me { id billing { plan trialEndsAt currentPeriodEndsAt cancelAtPeriodEnd canManageBilling paymentFailed priceLabel } }\n  }\n": types.BillingDocument,
    "\n  mutation StartBillingCheckout {\n    startBillingCheckout(input: {}) { url errors }\n  }\n": types.StartBillingCheckoutDocument,
    "\n  mutation StartBillingPortal {\n    startBillingPortal(input: {}) { url errors }\n  }\n": types.StartBillingPortalDocument,
    "\n  mutation DeleteExperience($id: ID!) {\n    deleteExperience(input: { id: $id }) {\n      errors\n    }\n  }\n": types.DeleteExperienceDocument,
    "\n  mutation DeleteProject($id: ID!) {\n    deleteProject(input: { id: $id }) {\n      errors\n    }\n  }\n": types.DeleteProjectDocument,
    "\n  mutation DeleteEducation($id: ID!) {\n    deleteEducation(input: { id: $id }) {\n      errors\n    }\n  }\n": types.DeleteEducationDocument,
    "\n  mutation DeleteSkill($id: ID!) {\n    deleteSkill(input: { id: $id }) {\n      errors\n    }\n  }\n": types.DeleteSkillDocument,
    "\n  mutation DeleteCareerContext($id: ID!) {\n    deleteCareerContext(input: { id: $id }) {\n      errors\n    }\n  }\n": types.DeleteCareerContextDocument,
    "\n  mutation ClearCareerLibrary {\n    clearCareerLibrary(input: {}) {\n      errors\n    }\n  }\n": types.ClearCareerLibraryDocument,
    "\n  mutation MergeExperiences($targetId: ID!, $sourceId: ID!) {\n    mergeExperiences(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n": types.MergeExperiencesDocument,
    "\n  mutation MergeProjects($targetId: ID!, $sourceId: ID!) {\n    mergeProjects(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n": types.MergeProjectsDocument,
    "\n  mutation MergeEducations($targetId: ID!, $sourceId: ID!) {\n    mergeEducations(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n": types.MergeEducationsDocument,
    "\n  mutation DeleteCertification($id: ID!) {\n    deleteCertification(input: { id: $id }) {\n      errors\n    }\n  }\n": types.DeleteCertificationDocument,
    "\n  mutation MergeCertifications($targetId: ID!, $sourceId: ID!) {\n    mergeCertifications(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n": types.MergeCertificationsDocument,
    "\n  query CareerLibrary {\n    me {\n      id\n      name\n      contactEmail\n      phone\n      location\n      links {\n        label\n        url\n      }\n      summary\n      includeSummary\n    }\n    experiences {\n      id\n      company\n      title\n      location\n      startDate\n      endDate\n      description\n      highlights {\n        id\n        content\n        position\n      }\n    }\n    projects {\n      id\n      name\n      role\n      url\n      startDate\n      endDate\n      ongoing\n      description\n    }\n    educations {\n      id\n      institution\n      degree\n      fieldOfStudy\n      startDate\n      endDate\n      ongoing\n      description\n    }\n    certifications {\n      id\n      name\n      issuer\n      issuedDate\n      issuedDatePrecision\n      expiryDate\n      expiryDatePrecision\n      credentialId\n      credentialUrl\n      description\n    }\n    skills {\n      id\n      name\n      category\n      position\n    }\n    careerContexts {\n      id\n      requirement\n      response\n    }\n  }\n": types.CareerLibraryDocument,
    "\n  mutation ReorderSkills($orderedIds: [ID!]!) {\n    reorderSkills(input: { orderedIds: $orderedIds }) {\n      errors\n    }\n  }\n": types.ReorderSkillsDocument,
    "\n  mutation MoveExperienceHighlight($highlightId: ID!, $experienceId: ID!, $position: Int!) {\n    moveExperienceHighlight(input: { highlightId: $highlightId, experienceId: $experienceId, position: $position }) {\n      experience {\n        id\n        highlights {\n          id\n          content\n          position\n        }\n      }\n      sourceExperience {\n        id\n        highlights {\n          id\n          content\n          position\n        }\n      }\n      errors\n    }\n  }\n": types.MoveExperienceHighlightDocument,
    "\n  mutation UpdateProfile($attributes: ProfileAttributesInput!) {\n    updateProfile(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": types.UpdateProfileDocument,
    "\n  mutation CreateExperience($attributes: ExperienceAttributesInput!, $highlights: [String!]) {\n    createExperience(input: { attributes: $attributes, highlights: $highlights }) {\n      errors\n    }\n  }\n": types.CreateExperienceDocument,
    "\n  mutation UpdateExperience($id: ID!, $attributes: ExperienceAttributesInput!, $highlights: [String!]) {\n    updateExperience(input: { id: $id, attributes: $attributes, highlights: $highlights }) {\n      errors\n    }\n  }\n": types.UpdateExperienceDocument,
    "\n  mutation CreateProject($attributes: ProjectAttributesInput!) {\n    createProject(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": types.CreateProjectDocument,
    "\n  mutation UpdateProject($id: ID!, $attributes: ProjectAttributesInput!) {\n    updateProject(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": types.UpdateProjectDocument,
    "\n  mutation CreateEducation($attributes: EducationAttributesInput!) {\n    createEducation(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": types.CreateEducationDocument,
    "\n  mutation UpdateEducation($id: ID!, $attributes: EducationAttributesInput!) {\n    updateEducation(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": types.UpdateEducationDocument,
    "\n  mutation CreateSkill($attributes: SkillAttributesInput!) {\n    createSkill(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": types.CreateSkillDocument,
    "\n  mutation UpdateSkill($id: ID!, $attributes: SkillAttributesInput!) {\n    updateSkill(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": types.UpdateSkillDocument,
    "\n  mutation CreateCareerContext($attributes: CareerContextAttributesInput!) {\n    createCareerContext(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": types.CreateCareerContextDocument,
    "\n  mutation UpdateCareerContext($id: ID!, $attributes: CareerContextAttributesInput!) {\n    updateCareerContext(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": types.UpdateCareerContextDocument,
    "\n  mutation CreateCertification($attributes: CertificationAttributesInput!) {\n    createCertification(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n": types.CreateCertificationDocument,
    "\n  mutation UpdateCertification($id: ID!, $attributes: CertificationAttributesInput!) {\n    updateCertification(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": types.UpdateCertificationDocument,
    "\n  query LibraryEdit($kind: String!, $recordId: ID!) {\n    libraryEdit(kind: $kind, recordId: $recordId) {\n      stale\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n    }\n  }\n": types.LibraryEditDocument,
    "\n  mutation StartLibraryEdit($kind: String, $recordId: ID, $feedback: String!, $previousTaskId: ID, $skip: Boolean!) {\n    startLibraryEdit(input: {kind: $kind, recordId: $recordId, feedback: $feedback, previousTaskId: $previousTaskId, skip: $skip}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n": types.StartLibraryEditDocument,
    "\n  mutation AcceptLibraryEdit($aiTaskId: ID!) {\n    acceptLibraryEdit(input: {aiTaskId: $aiTaskId}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n    }\n  }\n": types.AcceptLibraryEditDocument,
    "\n  mutation DiscardLibraryEdit($aiTaskId: ID!) {\n    discardLibraryEdit(input: {aiTaskId: $aiTaskId}) { aiTask { id status } errors }\n  }\n": types.DiscardLibraryEditDocument,
    "\n  mutation AnswerLibraryReview($reviewTaskId: ID!, $kind: String!, $recordId: ID!, $answers: [LibraryReviewAnswerInput!]!) {\n    answerLibraryReview(input: {reviewTaskId: $reviewTaskId, kind: $kind, recordId: $recordId, answers: $answers}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n": types.AnswerLibraryReviewDocument,
    "\n  query LibraryReview($section: String!) {\n    libraryReview(section: $section) {\n      aiTask { id status errorMessage }\n      assessments { kind recordId field color reason question questions reviewTaskId stale }\n    }\n  }\n": types.LibraryReviewDocument,
    "\n  mutation ReviewLibrarySection($section: String!) {\n    reviewLibrarySection(input: { section: $section }) {\n      aiTask { id status errorMessage }\n      errors\n      errorCode\n\n    }\n  }\n": types.ReviewLibrarySectionDocument,
    "\n  mutation DismissLibraryReview($reviewTaskId: ID!, $kind: String!, $recordId: ID!, $scope: String!) {\n    dismissLibraryReview(input: { reviewTaskId: $reviewTaskId, kind: $kind, recordId: $recordId, scope: $scope }) {\n      errors\n    }\n  }\n": types.DismissLibraryReviewDocument,
    "\n  query ChatWorkspace($cursor: String) {\n    chatSettings { maxInputCharacters summarizeEveryUserMessages }\n    chatConversations(cursor: $cursor) {\n      conversations { id title createdAt updatedAt }\n      nextCursor errors\n    }\n  }\n": types.ChatWorkspaceDocument,
    "\n  query ChatConversation($id: ID!, $cursor: String) {\n    chatConversation(id: $id) {\n      id title createdAt updatedAt\n      messages(cursor: $cursor) {\n        messages { id role content position createdAt thumbsDown thumbsUp }\n        nextCursor errors\n      }\n    }\n  }\n": types.ChatConversationDocument,
    "\n  mutation CreateChatConversation {\n    createChatConversation(input: {}) {\n      conversation { id title createdAt updatedAt }\n      errors\n    }\n  }\n": types.CreateChatConversationDocument,
    "\n  mutation SetChatMessageFeedback($conversationId: ID!, $messageId: ID!, $thumbsDown: Boolean, $thumbsUp: Boolean) {\n    setChatMessageFeedback(input: { conversationId: $conversationId, messageId: $messageId, thumbsDown: $thumbsDown, thumbsUp: $thumbsUp }) {\n      message { id thumbsDown thumbsUp }\n      errors\n    }\n  }\n": types.SetChatMessageFeedbackDocument,
    "\n  query ChatOperation($id: ID!) {\n    chatConversation(id: $id) {\n      id\n      latestOperation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n    }\n  }\n": types.ChatOperationDocument,
    "\n  subscription ChatConversationUpdated($id: ID!) {\n    chatConversationUpdated(id: $id) {\n      id\n      latestOperation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n    }\n  }\n": types.ChatConversationUpdatedDocument,
    "\n  mutation SendChatMessage($input: SendMessageInput!) {\n    sendChatMessage(input: $input) {\n      operation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n      errors\n      errorCode\n\n    }\n  }\n": types.SendChatMessageDocument,
    "\n  mutation RetryChatMessage($input: RetryMessageInput!) {\n    retryChatMessage(input: $input) {\n      operation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n      errors\n      errorCode\n\n    }\n  }\n": types.RetryChatMessageDocument,
    "\n  mutation AuthorizeChatOutput($input: AuthorizeAiExecutionStreamInput!) {\n    authorizeAiExecutionStream(input: $input) { token expiresAt errors }\n  }\n": types.AuthorizeChatOutputDocument,
    "\n  mutation JoinDemoGuide {\n    joinDemoGuide(input: {}) { livekitUrl token connectionId errors errorCode }\n  }\n": types.JoinDemoGuideDocument,
    "\n  mutation EndDemoGuide($connectionId: ID!) {\n    endDemoGuide(input: {connectionId: $connectionId}) { errors errorCode }\n  }\n": types.EndDemoGuideDocument,
    "\n  mutation AnalyzeJobGaps($jobId: ID!) {\n    analyzeJobGaps(input: { jobId: $jobId }) {\n      aiTask {\n        id\n        status\n        result\n        errorMessage\n        createdAt\n      }\n      errors\n      errorCode\n    }\n  }\n": types.AnalyzeJobGapsDocument,
    "\n  mutation SaveGapResponse($jobId: ID!, $requirement: String!, $body: String!, $addToLibrary: Boolean!) {\n    saveGapResponse(input: { jobId: $jobId, requirement: $requirement, body: $body, addToLibrary: $addToLibrary }) {\n      jobGapResponse {\n        id\n        requirement\n        body\n        careerContext {\n          id\n        }\n      }\n      errors\n    }\n  }\n": types.SaveGapResponseDocument,
    "\n  mutation SetGapDismissal($jobId: ID!, $requirement: String!, $dismissed: Boolean!) {\n    setGapDismissal(input: { jobId: $jobId, requirement: $requirement, dismissed: $dismissed }) {\n      job {\n        id\n        dismissedRequirements\n      }\n      errors\n    }\n  }\n": types.SetGapDismissalDocument,
    "\n  query JobPipeline {\n    jobPipeline {\n      nextStep\n      job {\n        id\n        title\n        company\n        location\n        stage\n        createdAt\n        appliedAt\n      }\n    }\n  }\n": types.JobPipelineDocument,
    "\n  query RunningAiTasks {\n    runningAiTasks {\n      id\n      label\n      destination\n    }\n  }\n": types.RunningAiTasksDocument,
    "\n  query InterviewQuestionBank {\n    interviewQuestions {\n      id position retiredAt questionText answerText answerFormat answerDrafts memoryAnchor feedback feedbackOutdated answered progress\n      latestTask { id status taskType }\n      questionSet { id number setType createdAt }\n    }\n  }\n": types.InterviewQuestionBankDocument,
    "\n  query InterviewSets {\n    interviewQuestionSets {\n      id number setType createdAt\n      latestTask { id status errorMessage }\n      questions { id answerText }\n    }\n  }\n": types.InterviewSetsDocument,
    "\n  query InterviewSet($id: ID!) {\n    interviewQuestionSet(id: $id) {\n      id number setType origin createdAt\n      latestTask { id status errorMessage result }\n      questions { id avoided position questionText answerText answerFormat answerDrafts memoryAnchor answerRevision questionRevision feedback feedbackQuestionRevision feedbackAnswerRevision feedbackOutdated answered progress latestTask { id status taskType errorMessage } }\n    }\n  }\n": types.InterviewSetDocument,
    "\n  mutation GenerateInterviewSet($setType: InterviewQuestionSetTypeEnum!) {\n    generateInterviewQuestionSet(input: { setType: $setType }) {\n      errors\n      errorCode\n      aiTask { id input }\n    }\n  }\n": types.GenerateInterviewSetDocument,
    "\n  mutation DeleteInterviewSet($id: ID!) {\n    deleteInterviewQuestionSet(input: { id: $id }) { errors }\n  }\n": types.DeleteInterviewSetDocument,
    "\n  mutation SaveInterviewAnswer($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    saveInterviewAnswer(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors question { id answerText answerFormat answerDrafts memoryAnchor answerRevision feedbackOutdated answered progress }\n    }\n  }\n": types.SaveInterviewAnswerDocument,
    "\n  mutation RequestInterviewFeedback($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    requestInterviewAnswerFeedback(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n": types.RequestInterviewFeedbackDocument,
    "\n  mutation RegenerateInterviewQuestion($questionSetId: ID!, $questionId: ID!, $confirmed: Boolean!) {\n    regenerateInterviewQuestion(input: { questionSetId: $questionSetId, questionId: $questionId, confirmed: $confirmed }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n": types.RegenerateInterviewQuestionDocument,
    "\n  mutation AvoidInterviewQuestion($questionSetId: ID!, $questionId: ID!, $expectedRevision: Int!) {\n    avoidInterviewQuestion(input: {questionSetId: $questionSetId, questionId: $questionId, expectedRevision: $expectedRevision}) {\n      saved errors\n    }\n  }\n": types.AvoidInterviewQuestionDocument,
    "\n  mutation DeleteInterviewQuestion($questionSetId: ID!, $questionId: ID!) {\n    deleteInterviewQuestion(input: { questionSetId: $questionSetId, questionId: $questionId }) { errors }\n  }\n": types.DeleteInterviewQuestionDocument,
    "\n  mutation CreateCustomInterviewQuestion($setType: InterviewQuestionSetTypeEnum!, $questionText: String!, $answerText: String!) {\n    createCustomInterviewQuestion(input: { setType: $setType, questionText: $questionText, answerText: $answerText }) {\n      errors questionSet { id }\n    }\n  }\n": types.CreateCustomInterviewQuestionDocument,
    "\n  mutation GenerateInterviewMemoryAnchor($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    generateInterviewMemoryAnchor(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n": types.GenerateInterviewMemoryAnchorDocument,
    "\n  fragment InterviewSnapshot on InterviewSession {\n    id status interviewType conversationMode executionMode speechPlaybackMode preparedRole revision answerCap currentQuestionPosition expiresAt\n    feedback { id status content attemptCount aiTaskId deadline }\n    review { operationId answerMessageId promptMessageId coaching }\n    setup { questionCount questionFormat difficulty interviewer focusAreas }\n    jobContext { id title company description requirements responsibilities niceToHaves }\n    questions { id content questionType position acceptedAnswerCount skipped liveFeedback }\n    messages { id questionId kind position content avoided acknowledgement spokenContent coaching careerReferences { id status canRetry attemptCount aiTaskId deadline references { sourceType sourceId title body } } clarification { id status explanation attemptCount aiTaskId deadline } }\n    operations { id questionId messageId kind status failureCode checkpoint submissionKey canRetry reviewTranscript expectedRevision }\n  }\n": types.InterviewSnapshotFragmentDoc,
    "\n  query InterviewSession($id: ID!) { interviewSession(id: $id) { ...InterviewSnapshot } }\n": types.InterviewSessionDocument,
    "\n  subscription InterviewSessionUpdated($id: ID!) { interviewSessionUpdated(id: $id) { ...InterviewSnapshot } }\n": types.InterviewSessionUpdatedDocument,
    "\n  mutation StartInterview($careerFocus: String, $setup: InterviewSetupInput, $jobId: ID, $conversationMode: ConversationModeEnum) { startInterview(input: {careerFocus: $careerFocus, setup: $setup, jobId: $jobId, conversationMode: $conversationMode}) { interview { ...InterviewSnapshot } errors errorCode } }\n": types.StartInterviewDocument,
    "\n  mutation StartInterviewFrom($fromInterviewId: ID!) { startInterview(input: {fromInterviewId: $fromInterviewId}) { interview { ...InterviewSnapshot } errors errorCode } }\n": types.StartInterviewFromDocument,
    "\n  mutation AuthorizeInterviewRecording($input: AuthorizeInterviewRecordingInput!) {\n    authorizeInterviewRecording(input: $input) { upload { mediaId uploadUrl headers expiresIn } errors }\n  }\n": types.AuthorizeInterviewRecordingDocument,
    "\n  mutation RegisterInterviewRecording($input: RegisterInterviewRecordingInput!) {\n    registerInterviewRecording(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n": types.RegisterInterviewRecordingDocument,
    "\n  mutation SubmitInterviewTurn($input: SubmitInterviewTurnInput!) {\n    submitInterviewTurn(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n": types.SubmitInterviewTurnDocument,
    "\n  mutation RetryInterviewOperation($input: RetryInterviewOperationInput!) {\n    retryInterviewOperation(input: $input) { interview { ...InterviewSnapshot } errors errorCode }\n  }\n": types.RetryInterviewOperationDocument,
    "\n  mutation InterviewPlayback($input: InterviewPlaybackInput!) {\n    interviewPlayback(input: $input) { playback { playbackUrl expiresIn contentType } errors }\n  }\n": types.InterviewPlaybackDocument,
    "\n  mutation BeginInterview($interviewId: ID!) {\n    beginInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors }\n  }\n": types.BeginInterviewDocument,
    "\n  mutation JoinLiveInterview($interviewId: ID!) {\n    joinLiveInterview(input: {interviewId: $interviewId}) { url token roomName expiresAt interview { ...InterviewSnapshot } errors errorCode }\n  }\n": types.JoinLiveInterviewDocument,
    "\n  query LiveInterviewAllowance { me { id liveInterviewRefusal } }\n": types.LiveInterviewAllowanceDocument,
    "\n  mutation EndLiveInterview($interviewId: ID!) {\n    endLiveInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors errorCode }\n  }\n": types.EndLiveInterviewDocument,
    "\n  mutation AbandonInterview($interviewId: ID!) {\n    abandonInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors }\n  }\n": types.AbandonInterviewDocument,
    "\n  query RecentInterviewSessions {\n    recentInterviewSessions { id status createdAt currentQuestionPosition questions { id } jobContext { id title company } }\n  }\n": types.RecentInterviewSessionsDocument,
    "\n  mutation StartRecordedTranscription($input: StartRecordedTranscriptionInput!) {\n    startRecordedTranscription(input: $input) { operationId interview { ...InterviewSnapshot } errors errorCode }\n  }\n": types.StartRecordedTranscriptionDocument,
    "\n  mutation CancelRecordedTranscription($input: CancelRecordedTranscriptionInput!) {\n    cancelRecordedTranscription(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n": types.CancelRecordedTranscriptionDocument,
    "\n  mutation RequestInterviewClarification($input: RequestInterviewClarificationInput!) {\n    requestInterviewClarification(input: $input) {\n      clarification { id status explanation attemptCount aiTaskId deadline }\n      errors\n      errorCode\n    }\n  }\n": types.RequestInterviewClarificationDocument,
    "\n  mutation SkipInterviewQuestion($input: SkipInterviewQuestionInput!) {\n    skipInterviewQuestion(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n": types.SkipInterviewQuestionDocument,
    "\n  mutation AvoidInterviewPrompt($interviewId: ID!, $messageId: ID!) {\n    avoidInterviewPrompt(input: {interviewId: $interviewId, messageId: $messageId}) { saved errors errorCode }\n  }\n": types.AvoidInterviewPromptDocument,
    "\n  mutation RequestInterviewReferences($input: RequestInterviewReferencesInput!) {\n    requestInterviewReferences(input: $input) {\n      careerReferences { id status canRetry attemptCount aiTaskId deadline references { sourceType sourceId title body } }\n      errors\n      errorCode\n    }\n  }\n": types.RequestInterviewReferencesDocument,
    "\n  mutation RequestInterviewSessionFeedback($input: RequestInterviewSessionFeedbackInput!) {\n    requestInterviewSessionFeedback(input: $input) {\n      feedback { id status content attemptCount aiTaskId deadline }\n      errors\n      errorCode\n    }\n  }\n": types.RequestInterviewSessionFeedbackDocument,
    "\n  mutation AuthorizeInterviewOutput($input: AuthorizeAiExecutionStreamInput!) {\n    authorizeAiExecutionStream(input: $input) { token expiresAt errors }\n  }\n": types.AuthorizeInterviewOutputDocument,
    "\n  mutation ContinueInterview($interviewId: ID!, $operationId: ID!, $expectedRevision: Int!) {\n    continueInterview(input: {interviewId: $interviewId, operationId: $operationId, expectedRevision: $expectedRevision}) { interview { ...InterviewSnapshot } errors }\n  }\n": types.ContinueInterviewDocument,
    "fragment SavedInterviewRevision on InterviewSession { revision }": types.SavedInterviewRevisionFragmentDoc,
    "\n  mutation AuthorizeInterviewTranscription($input: AuthorizeInterviewTranscriptionInput!) {\n    authorizeInterviewTranscription(input: $input) { captureId token errors errorCode }\n  }\n": types.AuthorizeInterviewTranscriptionDocument,
    "\n  query JobBoardSearch($keyword: String!, $remoteOnly: Boolean!, $cursor: String, $experienceLevels: [JobBoardExperienceLevel!]!, $filters: JobBoardFiltersInput) {\n    jobBoardSearch(keyword: $keyword, remoteOnly: $remoteOnly, cursor: $cursor, experienceLevels: $experienceLevels, filters: $filters) {\n      listings {\n        id\n        title\n        company\n        location\n        description\n        applicationUrl\n        remoteType\n        published\n        employmentType\n        salaryText\n        salaryCurrency\n        hasRemote\n        savedJob { id }\n      }\n      nextCursor\n      retrievedAt\n      stale\n      errors\n    }\n  }\n": types.JobBoardSearchDocument,
    "\n  mutation ImportJobBoardListing($listingId: ID!) {\n    importJobBoardListing(input: { listingId: $listingId }) {\n      job { id }\n      warnings\n      errors\n    }\n  }\n": types.ImportJobBoardListingDocument,
    "\n  query JobBoardLocations($query: String!) {\n    jobBoardLocations(query: $query) {\n      locations { kind providerId label }\n      errors\n    }\n  }\n": types.JobBoardLocationsDocument,
    "\n  query JobBoardSearchIdeas {\n    me { id jobTitleSuggestions }\n  }\n": types.JobBoardSearchIdeasDocument,
    "\n  query Jobs {\n    jobs {\n      id\n      title\n      company\n      location\n      stage\n      url\n      createdAt\n    }\n  }\n": types.JobsDocument,
    "\n  query Job($id: ID!) {\n    job(id: $id) {\n      id\n      title\n      company\n      location\n      stage\n      url\n      description\n      notes\n      appliedAt\n      requirements\n      responsibilities\n      niceToHaves\n      gapResponses {\n        id\n        requirement\n        body\n        careerContext {\n          id\n        }\n      }\n      dismissedRequirements\n      latestGapAnalysis {\n        id\n        status\n        result\n        errorMessage\n        createdAt\n      }\n      resume {\n        id\n      }\n    }\n  }\n": types.JobDocument,
    "\n  mutation CreateJob($attributes: JobAttributesInput!) {\n    createJob(input: { attributes: $attributes }) {\n      job {\n        id\n      }\n      errors\n    }\n  }\n": types.CreateJobDocument,
    "\n  mutation UpdateJob($id: ID!, $attributes: JobAttributesInput!) {\n    updateJob(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n": types.UpdateJobDocument,
    "\n  mutation MoveJobToStage($id: ID!, $stage: JobStageEnum!) {\n    moveJobToStage(input: { id: $id, stage: $stage }) {\n      errors\n    }\n  }\n": types.MoveJobToStageDocument,
    "\n  mutation ArchiveJob($id: ID!) {\n    archiveJob(input: { id: $id }) {\n      errors\n    }\n  }\n": types.ArchiveJobDocument,
    "\n  mutation ScrapeJob($url: String!) {\n    scrapeJob(input: { url: $url }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n": types.ScrapeJobDocument,
    "\n  mutation ParseJobPosting($text: String!) {\n    parseJobPosting(input: { text: $text }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n": types.ParseJobPostingDocument,
    "\n  query SkillMatches {\n    skills {\n      id\n      name\n      position\n    }\n  }\n": types.SkillMatchesDocument,
    "\n  mutation ParseResume($file: Upload!) {\n    parseResume(input: { file: $file }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n": types.ParseResumeDocument,
    "\n  mutation ImportParsedResume($aiTaskId: ID!, $parsedResume: JSON!) {\n    importParsedResume(input: { aiTaskId: $aiTaskId, parsedResume: $parsedResume }) {\n      aiTask {\n        id\n        acceptedAt\n        result\n      }\n      errors\n    }\n  }\n": types.ImportParsedResumeDocument,
    "\n  query TailorJob($id: ID!) {\n    job(id: $id) {\n      id\n      title\n      company\n      resume {\n        id\n        title\n        includeSummary\n        sections {\n          id\n          sectionType\n          title\n          position\n          content\n        }\n      }\n      latestTailoring {\n        id\n        status\n        acceptedAt\n        result\n        input\n        errorMessage\n      }\n    }\n  }\n": types.TailorJobDocument,
    "\n  mutation StartResumeTailoring($jobId: ID!) {\n    startResumeTailoring(input: { jobId: $jobId }) {\n      aiTask {\n        id\n        status\n        input\n      }\n      errors\n      errorCode\n\n    }\n  }\n": types.StartResumeTailoringDocument,
    "\n  mutation SaveTailoredResume($aiTaskId: ID!, $sections: JSON, $includeSummary: Boolean) {\n    saveTailoredResume(input: { aiTaskId: $aiTaskId, sections: $sections, includeSummary: $includeSummary }) {\n      resume {\n        id\n        title\n      }\n      errors\n    }\n  }\n": types.SaveTailoredResumeDocument,
    "\n  mutation UpdateResume($id: ID!, $sections: JSON!, $includeSummary: Boolean, $sectionOrder: [ID!]) {\n    updateResume(input: { id: $id, sections: $sections, includeSummary: $includeSummary, sectionOrder: $sectionOrder }) {\n      resume {\n        id\n        title\n        includeSummary\n        sections {\n          id\n          sectionType\n          title\n          position\n          content\n        }\n      }\n      errors\n    }\n  }\n": types.UpdateResumeDocument,
    "\n  query DefaultSectionOrder {\n    me {\n      id\n      resumeSectionOrder\n    }\n  }\n": types.DefaultSectionOrderDocument,
    "\n  mutation SaveDefaultSectionOrder($order: [ResumeSectionTypeEnum!]!) {\n    updateProfile(input: { attributes: { resumeSectionOrder: $order } }) {\n      user {\n        id\n        resumeSectionOrder\n      }\n      errors\n    }\n  }\n": types.SaveDefaultSectionOrderDocument,
    "\n  mutation DeleteResume($id: ID!) {\n    deleteResume(input: { id: $id }) {\n      resume {\n        id\n      }\n      errors\n    }\n  }\n": types.DeleteResumeDocument,
    "\n  query Resumes {\n    resumes {\n      id\n      title\n      updatedAt\n      job {\n        id\n        title\n        company\n      }\n    }\n  }\n": types.ResumesDocument,
    "\n  query Resume($id: ID!) {\n    resume(id: $id) {\n      id\n      title\n      job {\n        id\n        title\n        company\n      }\n      includeSummary\n      sections {\n        id\n        sectionType\n        title\n        position\n        content\n      }\n    }\n  }\n": types.ResumeDocument,
    "\n  mutation GenerateStudyGuide($jobId: ID!) {\n    generateStudyGuide(input: {jobId: $jobId}) {\n      aiTask { id status errorMessage createdAt studyGuideRetryAfterSeconds }\n      errors\n      errorCode\n\n    }\n  }\n": types.GenerateStudyGuideDocument,
    "\n  query StudyQuestionCollection($jobId: ID!, $cursor: String) {\n    job(id: $jobId) {\n      id\n      studyGuideDescriptionFingerprint\n      studyQuestionBatches(cursor: $cursor) {\n        batches { id result sourceDescriptionFingerprint outOfDate }\n        endCursor totalQuestions errors\n      }\n      latestStudyGuideTask { id status errorMessage createdAt studyGuideRetryAfterSeconds }\n    }\n  }\n": types.StudyQuestionCollectionDocument,
    "\n  query SummaryGeneration($targetKind: String!, $targetId: ID) {\n    summaryGeneration(targetKind: $targetKind, targetId: $targetId) {\n      stale\n      aiTask { id status result errorMessage acceptedAt }\n    }\n  }\n": types.SummaryGenerationDocument,
    "\n  mutation StartSummaryGeneration($targetKind: String!, $targetId: ID) {\n    startSummaryGeneration(input: {targetKind: $targetKind, targetId: $targetId}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n": types.StartSummaryGenerationDocument,
    "\n  mutation AcceptSummaryGeneration($aiTaskId: ID!, $text: String!) {\n    acceptSummaryGeneration(input: {aiTaskId: $aiTaskId, text: $text}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n    }\n  }\n": types.AcceptSummaryGenerationDocument,
    "\n  mutation DiscardSummaryGeneration($aiTaskId: ID!) {\n    discardSummaryGeneration(input: {aiTaskId: $aiTaskId}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n    }\n  }\n": types.DiscardSummaryGenerationDocument,
};

/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 *
 *
 * @example
 * ```ts
 * const query = graphql(`query GetUser($id: ID!) { user(id: $id) { name } }`);
 * ```
 *
 * The query argument is unknown!
 * Please regenerate the types.
 */
export function graphql(source: string): unknown;

/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query AccountExport {\n    accountExport\n  }\n"): (typeof documents)["\n  query AccountExport {\n    accountExport\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  subscription AiTaskUpdated($id: ID!) {\n    aiTaskUpdated(id: $id) {\n      id\n      taskType\n      status\n      result\n      input\n      pendingQuestions\n      errorMessage\n      acceptedAt\n      createdAt\n      job {\n        id\n      }\n    }\n  }\n"): (typeof documents)["\n  subscription AiTaskUpdated($id: ID!) {\n    aiTaskUpdated(id: $id) {\n      id\n      taskType\n      status\n      result\n      input\n      pendingQuestions\n      errorMessage\n      acceptedAt\n      createdAt\n      job {\n        id\n      }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  subscription TaskOutcome {\n    aiTaskFinished {\n      cursor\n      outcome {\n        id\n        taskId\n        status\n        title\n        destination\n        completedAt\n      }\n    }\n  }\n"): (typeof documents)["\n  subscription TaskOutcome {\n    aiTaskFinished {\n      cursor\n      outcome {\n        id\n        taskId\n        status\n        title\n        destination\n        completedAt\n      }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query TaskOutcomes($after: String!, $through: String!) {\n    taskOutcomes(after: $after, through: $through) {\n      cursor\n      hasMore\n      outcomes {\n        id\n        taskId\n        status\n        title\n        destination\n        completedAt\n      }\n    }\n  }\n"): (typeof documents)["\n  query TaskOutcomes($after: String!, $through: String!) {\n    taskOutcomes(after: $after, through: $through) {\n      cursor\n      hasMore\n      outcomes {\n        id\n        taskId\n        status\n        title\n        destination\n        completedAt\n      }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query Billing {\n    me { id billing { plan trialEndsAt currentPeriodEndsAt cancelAtPeriodEnd canManageBilling paymentFailed priceLabel } }\n  }\n"): (typeof documents)["\n  query Billing {\n    me { id billing { plan trialEndsAt currentPeriodEndsAt cancelAtPeriodEnd canManageBilling paymentFailed priceLabel } }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation StartBillingCheckout {\n    startBillingCheckout(input: {}) { url errors }\n  }\n"): (typeof documents)["\n  mutation StartBillingCheckout {\n    startBillingCheckout(input: {}) { url errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation StartBillingPortal {\n    startBillingPortal(input: {}) { url errors }\n  }\n"): (typeof documents)["\n  mutation StartBillingPortal {\n    startBillingPortal(input: {}) { url errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DeleteExperience($id: ID!) {\n    deleteExperience(input: { id: $id }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation DeleteExperience($id: ID!) {\n    deleteExperience(input: { id: $id }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DeleteProject($id: ID!) {\n    deleteProject(input: { id: $id }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation DeleteProject($id: ID!) {\n    deleteProject(input: { id: $id }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DeleteEducation($id: ID!) {\n    deleteEducation(input: { id: $id }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation DeleteEducation($id: ID!) {\n    deleteEducation(input: { id: $id }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DeleteSkill($id: ID!) {\n    deleteSkill(input: { id: $id }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation DeleteSkill($id: ID!) {\n    deleteSkill(input: { id: $id }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DeleteCareerContext($id: ID!) {\n    deleteCareerContext(input: { id: $id }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation DeleteCareerContext($id: ID!) {\n    deleteCareerContext(input: { id: $id }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ClearCareerLibrary {\n    clearCareerLibrary(input: {}) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation ClearCareerLibrary {\n    clearCareerLibrary(input: {}) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation MergeExperiences($targetId: ID!, $sourceId: ID!) {\n    mergeExperiences(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation MergeExperiences($targetId: ID!, $sourceId: ID!) {\n    mergeExperiences(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation MergeProjects($targetId: ID!, $sourceId: ID!) {\n    mergeProjects(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation MergeProjects($targetId: ID!, $sourceId: ID!) {\n    mergeProjects(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation MergeEducations($targetId: ID!, $sourceId: ID!) {\n    mergeEducations(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation MergeEducations($targetId: ID!, $sourceId: ID!) {\n    mergeEducations(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DeleteCertification($id: ID!) {\n    deleteCertification(input: { id: $id }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation DeleteCertification($id: ID!) {\n    deleteCertification(input: { id: $id }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation MergeCertifications($targetId: ID!, $sourceId: ID!) {\n    mergeCertifications(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation MergeCertifications($targetId: ID!, $sourceId: ID!) {\n    mergeCertifications(input: { targetId: $targetId, sourceId: $sourceId }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query CareerLibrary {\n    me {\n      id\n      name\n      contactEmail\n      phone\n      location\n      links {\n        label\n        url\n      }\n      summary\n      includeSummary\n    }\n    experiences {\n      id\n      company\n      title\n      location\n      startDate\n      endDate\n      description\n      highlights {\n        id\n        content\n        position\n      }\n    }\n    projects {\n      id\n      name\n      role\n      url\n      startDate\n      endDate\n      ongoing\n      description\n    }\n    educations {\n      id\n      institution\n      degree\n      fieldOfStudy\n      startDate\n      endDate\n      ongoing\n      description\n    }\n    certifications {\n      id\n      name\n      issuer\n      issuedDate\n      issuedDatePrecision\n      expiryDate\n      expiryDatePrecision\n      credentialId\n      credentialUrl\n      description\n    }\n    skills {\n      id\n      name\n      category\n      position\n    }\n    careerContexts {\n      id\n      requirement\n      response\n    }\n  }\n"): (typeof documents)["\n  query CareerLibrary {\n    me {\n      id\n      name\n      contactEmail\n      phone\n      location\n      links {\n        label\n        url\n      }\n      summary\n      includeSummary\n    }\n    experiences {\n      id\n      company\n      title\n      location\n      startDate\n      endDate\n      description\n      highlights {\n        id\n        content\n        position\n      }\n    }\n    projects {\n      id\n      name\n      role\n      url\n      startDate\n      endDate\n      ongoing\n      description\n    }\n    educations {\n      id\n      institution\n      degree\n      fieldOfStudy\n      startDate\n      endDate\n      ongoing\n      description\n    }\n    certifications {\n      id\n      name\n      issuer\n      issuedDate\n      issuedDatePrecision\n      expiryDate\n      expiryDatePrecision\n      credentialId\n      credentialUrl\n      description\n    }\n    skills {\n      id\n      name\n      category\n      position\n    }\n    careerContexts {\n      id\n      requirement\n      response\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ReorderSkills($orderedIds: [ID!]!) {\n    reorderSkills(input: { orderedIds: $orderedIds }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation ReorderSkills($orderedIds: [ID!]!) {\n    reorderSkills(input: { orderedIds: $orderedIds }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation MoveExperienceHighlight($highlightId: ID!, $experienceId: ID!, $position: Int!) {\n    moveExperienceHighlight(input: { highlightId: $highlightId, experienceId: $experienceId, position: $position }) {\n      experience {\n        id\n        highlights {\n          id\n          content\n          position\n        }\n      }\n      sourceExperience {\n        id\n        highlights {\n          id\n          content\n          position\n        }\n      }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation MoveExperienceHighlight($highlightId: ID!, $experienceId: ID!, $position: Int!) {\n    moveExperienceHighlight(input: { highlightId: $highlightId, experienceId: $experienceId, position: $position }) {\n      experience {\n        id\n        highlights {\n          id\n          content\n          position\n        }\n      }\n      sourceExperience {\n        id\n        highlights {\n          id\n          content\n          position\n        }\n      }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation UpdateProfile($attributes: ProfileAttributesInput!) {\n    updateProfile(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation UpdateProfile($attributes: ProfileAttributesInput!) {\n    updateProfile(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CreateExperience($attributes: ExperienceAttributesInput!, $highlights: [String!]) {\n    createExperience(input: { attributes: $attributes, highlights: $highlights }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation CreateExperience($attributes: ExperienceAttributesInput!, $highlights: [String!]) {\n    createExperience(input: { attributes: $attributes, highlights: $highlights }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation UpdateExperience($id: ID!, $attributes: ExperienceAttributesInput!, $highlights: [String!]) {\n    updateExperience(input: { id: $id, attributes: $attributes, highlights: $highlights }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation UpdateExperience($id: ID!, $attributes: ExperienceAttributesInput!, $highlights: [String!]) {\n    updateExperience(input: { id: $id, attributes: $attributes, highlights: $highlights }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CreateProject($attributes: ProjectAttributesInput!) {\n    createProject(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation CreateProject($attributes: ProjectAttributesInput!) {\n    createProject(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation UpdateProject($id: ID!, $attributes: ProjectAttributesInput!) {\n    updateProject(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation UpdateProject($id: ID!, $attributes: ProjectAttributesInput!) {\n    updateProject(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CreateEducation($attributes: EducationAttributesInput!) {\n    createEducation(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation CreateEducation($attributes: EducationAttributesInput!) {\n    createEducation(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation UpdateEducation($id: ID!, $attributes: EducationAttributesInput!) {\n    updateEducation(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation UpdateEducation($id: ID!, $attributes: EducationAttributesInput!) {\n    updateEducation(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CreateSkill($attributes: SkillAttributesInput!) {\n    createSkill(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation CreateSkill($attributes: SkillAttributesInput!) {\n    createSkill(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation UpdateSkill($id: ID!, $attributes: SkillAttributesInput!) {\n    updateSkill(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation UpdateSkill($id: ID!, $attributes: SkillAttributesInput!) {\n    updateSkill(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CreateCareerContext($attributes: CareerContextAttributesInput!) {\n    createCareerContext(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation CreateCareerContext($attributes: CareerContextAttributesInput!) {\n    createCareerContext(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation UpdateCareerContext($id: ID!, $attributes: CareerContextAttributesInput!) {\n    updateCareerContext(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation UpdateCareerContext($id: ID!, $attributes: CareerContextAttributesInput!) {\n    updateCareerContext(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CreateCertification($attributes: CertificationAttributesInput!) {\n    createCertification(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation CreateCertification($attributes: CertificationAttributesInput!) {\n    createCertification(input: { attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation UpdateCertification($id: ID!, $attributes: CertificationAttributesInput!) {\n    updateCertification(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation UpdateCertification($id: ID!, $attributes: CertificationAttributesInput!) {\n    updateCertification(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query LibraryEdit($kind: String!, $recordId: ID!) {\n    libraryEdit(kind: $kind, recordId: $recordId) {\n      stale\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n    }\n  }\n"): (typeof documents)["\n  query LibraryEdit($kind: String!, $recordId: ID!) {\n    libraryEdit(kind: $kind, recordId: $recordId) {\n      stale\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation StartLibraryEdit($kind: String, $recordId: ID, $feedback: String!, $previousTaskId: ID, $skip: Boolean!) {\n    startLibraryEdit(input: {kind: $kind, recordId: $recordId, feedback: $feedback, previousTaskId: $previousTaskId, skip: $skip}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n"): (typeof documents)["\n  mutation StartLibraryEdit($kind: String, $recordId: ID, $feedback: String!, $previousTaskId: ID, $skip: Boolean!) {\n    startLibraryEdit(input: {kind: $kind, recordId: $recordId, feedback: $feedback, previousTaskId: $previousTaskId, skip: $skip}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AcceptLibraryEdit($aiTaskId: ID!) {\n    acceptLibraryEdit(input: {aiTaskId: $aiTaskId}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation AcceptLibraryEdit($aiTaskId: ID!) {\n    acceptLibraryEdit(input: {aiTaskId: $aiTaskId}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DiscardLibraryEdit($aiTaskId: ID!) {\n    discardLibraryEdit(input: {aiTaskId: $aiTaskId}) { aiTask { id status } errors }\n  }\n"): (typeof documents)["\n  mutation DiscardLibraryEdit($aiTaskId: ID!) {\n    discardLibraryEdit(input: {aiTaskId: $aiTaskId}) { aiTask { id status } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AnswerLibraryReview($reviewTaskId: ID!, $kind: String!, $recordId: ID!, $answers: [LibraryReviewAnswerInput!]!) {\n    answerLibraryReview(input: {reviewTaskId: $reviewTaskId, kind: $kind, recordId: $recordId, answers: $answers}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n"): (typeof documents)["\n  mutation AnswerLibraryReview($reviewTaskId: ID!, $kind: String!, $recordId: ID!, $answers: [LibraryReviewAnswerInput!]!) {\n    answerLibraryReview(input: {reviewTaskId: $reviewTaskId, kind: $kind, recordId: $recordId, answers: $answers}) {\n      aiTask { id status result input pendingQuestions errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query LibraryReview($section: String!) {\n    libraryReview(section: $section) {\n      aiTask { id status errorMessage }\n      assessments { kind recordId field color reason question questions reviewTaskId stale }\n    }\n  }\n"): (typeof documents)["\n  query LibraryReview($section: String!) {\n    libraryReview(section: $section) {\n      aiTask { id status errorMessage }\n      assessments { kind recordId field color reason question questions reviewTaskId stale }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ReviewLibrarySection($section: String!) {\n    reviewLibrarySection(input: { section: $section }) {\n      aiTask { id status errorMessage }\n      errors\n      errorCode\n\n    }\n  }\n"): (typeof documents)["\n  mutation ReviewLibrarySection($section: String!) {\n    reviewLibrarySection(input: { section: $section }) {\n      aiTask { id status errorMessage }\n      errors\n      errorCode\n\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DismissLibraryReview($reviewTaskId: ID!, $kind: String!, $recordId: ID!, $scope: String!) {\n    dismissLibraryReview(input: { reviewTaskId: $reviewTaskId, kind: $kind, recordId: $recordId, scope: $scope }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation DismissLibraryReview($reviewTaskId: ID!, $kind: String!, $recordId: ID!, $scope: String!) {\n    dismissLibraryReview(input: { reviewTaskId: $reviewTaskId, kind: $kind, recordId: $recordId, scope: $scope }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query ChatWorkspace($cursor: String) {\n    chatSettings { maxInputCharacters summarizeEveryUserMessages }\n    chatConversations(cursor: $cursor) {\n      conversations { id title createdAt updatedAt }\n      nextCursor errors\n    }\n  }\n"): (typeof documents)["\n  query ChatWorkspace($cursor: String) {\n    chatSettings { maxInputCharacters summarizeEveryUserMessages }\n    chatConversations(cursor: $cursor) {\n      conversations { id title createdAt updatedAt }\n      nextCursor errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query ChatConversation($id: ID!, $cursor: String) {\n    chatConversation(id: $id) {\n      id title createdAt updatedAt\n      messages(cursor: $cursor) {\n        messages { id role content position createdAt thumbsDown thumbsUp }\n        nextCursor errors\n      }\n    }\n  }\n"): (typeof documents)["\n  query ChatConversation($id: ID!, $cursor: String) {\n    chatConversation(id: $id) {\n      id title createdAt updatedAt\n      messages(cursor: $cursor) {\n        messages { id role content position createdAt thumbsDown thumbsUp }\n        nextCursor errors\n      }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CreateChatConversation {\n    createChatConversation(input: {}) {\n      conversation { id title createdAt updatedAt }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation CreateChatConversation {\n    createChatConversation(input: {}) {\n      conversation { id title createdAt updatedAt }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation SetChatMessageFeedback($conversationId: ID!, $messageId: ID!, $thumbsDown: Boolean, $thumbsUp: Boolean) {\n    setChatMessageFeedback(input: { conversationId: $conversationId, messageId: $messageId, thumbsDown: $thumbsDown, thumbsUp: $thumbsUp }) {\n      message { id thumbsDown thumbsUp }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation SetChatMessageFeedback($conversationId: ID!, $messageId: ID!, $thumbsDown: Boolean, $thumbsUp: Boolean) {\n    setChatMessageFeedback(input: { conversationId: $conversationId, messageId: $messageId, thumbsDown: $thumbsDown, thumbsUp: $thumbsUp }) {\n      message { id thumbsDown thumbsUp }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query ChatOperation($id: ID!) {\n    chatConversation(id: $id) {\n      id\n      latestOperation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n    }\n  }\n"): (typeof documents)["\n  query ChatOperation($id: ID!) {\n    chatConversation(id: $id) {\n      id\n      latestOperation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  subscription ChatConversationUpdated($id: ID!) {\n    chatConversationUpdated(id: $id) {\n      id\n      latestOperation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n    }\n  }\n"): (typeof documents)["\n  subscription ChatConversationUpdated($id: ID!) {\n    chatConversationUpdated(id: $id) {\n      id\n      latestOperation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation SendChatMessage($input: SendMessageInput!) {\n    sendChatMessage(input: $input) {\n      operation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n      errors\n      errorCode\n\n    }\n  }\n"): (typeof documents)["\n  mutation SendChatMessage($input: SendMessageInput!) {\n    sendChatMessage(input: $input) {\n      operation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n      errors\n      errorCode\n\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation RetryChatMessage($input: RetryMessageInput!) {\n    retryChatMessage(input: $input) {\n      operation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n      errors\n      errorCode\n\n    }\n  }\n"): (typeof documents)["\n  mutation RetryChatMessage($input: RetryMessageInput!) {\n    retryChatMessage(input: $input) {\n      operation { id status message failureCode retryAt attemptId claimGeneration executionCount idempotencyKey updatedAt }\n      errors\n      errorCode\n\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AuthorizeChatOutput($input: AuthorizeAiExecutionStreamInput!) {\n    authorizeAiExecutionStream(input: $input) { token expiresAt errors }\n  }\n"): (typeof documents)["\n  mutation AuthorizeChatOutput($input: AuthorizeAiExecutionStreamInput!) {\n    authorizeAiExecutionStream(input: $input) { token expiresAt errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation JoinDemoGuide {\n    joinDemoGuide(input: {}) { livekitUrl token connectionId errors errorCode }\n  }\n"): (typeof documents)["\n  mutation JoinDemoGuide {\n    joinDemoGuide(input: {}) { livekitUrl token connectionId errors errorCode }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation EndDemoGuide($connectionId: ID!) {\n    endDemoGuide(input: {connectionId: $connectionId}) { errors errorCode }\n  }\n"): (typeof documents)["\n  mutation EndDemoGuide($connectionId: ID!) {\n    endDemoGuide(input: {connectionId: $connectionId}) { errors errorCode }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AnalyzeJobGaps($jobId: ID!) {\n    analyzeJobGaps(input: { jobId: $jobId }) {\n      aiTask {\n        id\n        status\n        result\n        errorMessage\n        createdAt\n      }\n      errors\n      errorCode\n    }\n  }\n"): (typeof documents)["\n  mutation AnalyzeJobGaps($jobId: ID!) {\n    analyzeJobGaps(input: { jobId: $jobId }) {\n      aiTask {\n        id\n        status\n        result\n        errorMessage\n        createdAt\n      }\n      errors\n      errorCode\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation SaveGapResponse($jobId: ID!, $requirement: String!, $body: String!, $addToLibrary: Boolean!) {\n    saveGapResponse(input: { jobId: $jobId, requirement: $requirement, body: $body, addToLibrary: $addToLibrary }) {\n      jobGapResponse {\n        id\n        requirement\n        body\n        careerContext {\n          id\n        }\n      }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation SaveGapResponse($jobId: ID!, $requirement: String!, $body: String!, $addToLibrary: Boolean!) {\n    saveGapResponse(input: { jobId: $jobId, requirement: $requirement, body: $body, addToLibrary: $addToLibrary }) {\n      jobGapResponse {\n        id\n        requirement\n        body\n        careerContext {\n          id\n        }\n      }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation SetGapDismissal($jobId: ID!, $requirement: String!, $dismissed: Boolean!) {\n    setGapDismissal(input: { jobId: $jobId, requirement: $requirement, dismissed: $dismissed }) {\n      job {\n        id\n        dismissedRequirements\n      }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation SetGapDismissal($jobId: ID!, $requirement: String!, $dismissed: Boolean!) {\n    setGapDismissal(input: { jobId: $jobId, requirement: $requirement, dismissed: $dismissed }) {\n      job {\n        id\n        dismissedRequirements\n      }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query JobPipeline {\n    jobPipeline {\n      nextStep\n      job {\n        id\n        title\n        company\n        location\n        stage\n        createdAt\n        appliedAt\n      }\n    }\n  }\n"): (typeof documents)["\n  query JobPipeline {\n    jobPipeline {\n      nextStep\n      job {\n        id\n        title\n        company\n        location\n        stage\n        createdAt\n        appliedAt\n      }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query RunningAiTasks {\n    runningAiTasks {\n      id\n      label\n      destination\n    }\n  }\n"): (typeof documents)["\n  query RunningAiTasks {\n    runningAiTasks {\n      id\n      label\n      destination\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query InterviewQuestionBank {\n    interviewQuestions {\n      id position retiredAt questionText answerText answerFormat answerDrafts memoryAnchor feedback feedbackOutdated answered progress\n      latestTask { id status taskType }\n      questionSet { id number setType createdAt }\n    }\n  }\n"): (typeof documents)["\n  query InterviewQuestionBank {\n    interviewQuestions {\n      id position retiredAt questionText answerText answerFormat answerDrafts memoryAnchor feedback feedbackOutdated answered progress\n      latestTask { id status taskType }\n      questionSet { id number setType createdAt }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query InterviewSets {\n    interviewQuestionSets {\n      id number setType createdAt\n      latestTask { id status errorMessage }\n      questions { id answerText }\n    }\n  }\n"): (typeof documents)["\n  query InterviewSets {\n    interviewQuestionSets {\n      id number setType createdAt\n      latestTask { id status errorMessage }\n      questions { id answerText }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query InterviewSet($id: ID!) {\n    interviewQuestionSet(id: $id) {\n      id number setType origin createdAt\n      latestTask { id status errorMessage result }\n      questions { id avoided position questionText answerText answerFormat answerDrafts memoryAnchor answerRevision questionRevision feedback feedbackQuestionRevision feedbackAnswerRevision feedbackOutdated answered progress latestTask { id status taskType errorMessage } }\n    }\n  }\n"): (typeof documents)["\n  query InterviewSet($id: ID!) {\n    interviewQuestionSet(id: $id) {\n      id number setType origin createdAt\n      latestTask { id status errorMessage result }\n      questions { id avoided position questionText answerText answerFormat answerDrafts memoryAnchor answerRevision questionRevision feedback feedbackQuestionRevision feedbackAnswerRevision feedbackOutdated answered progress latestTask { id status taskType errorMessage } }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation GenerateInterviewSet($setType: InterviewQuestionSetTypeEnum!) {\n    generateInterviewQuestionSet(input: { setType: $setType }) {\n      errors\n      errorCode\n      aiTask { id input }\n    }\n  }\n"): (typeof documents)["\n  mutation GenerateInterviewSet($setType: InterviewQuestionSetTypeEnum!) {\n    generateInterviewQuestionSet(input: { setType: $setType }) {\n      errors\n      errorCode\n      aiTask { id input }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DeleteInterviewSet($id: ID!) {\n    deleteInterviewQuestionSet(input: { id: $id }) { errors }\n  }\n"): (typeof documents)["\n  mutation DeleteInterviewSet($id: ID!) {\n    deleteInterviewQuestionSet(input: { id: $id }) { errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation SaveInterviewAnswer($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    saveInterviewAnswer(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors question { id answerText answerFormat answerDrafts memoryAnchor answerRevision feedbackOutdated answered progress }\n    }\n  }\n"): (typeof documents)["\n  mutation SaveInterviewAnswer($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    saveInterviewAnswer(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors question { id answerText answerFormat answerDrafts memoryAnchor answerRevision feedbackOutdated answered progress }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation RequestInterviewFeedback($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    requestInterviewAnswerFeedback(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n"): (typeof documents)["\n  mutation RequestInterviewFeedback($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    requestInterviewAnswerFeedback(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation RegenerateInterviewQuestion($questionSetId: ID!, $questionId: ID!, $confirmed: Boolean!) {\n    regenerateInterviewQuestion(input: { questionSetId: $questionSetId, questionId: $questionId, confirmed: $confirmed }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n"): (typeof documents)["\n  mutation RegenerateInterviewQuestion($questionSetId: ID!, $questionId: ID!, $confirmed: Boolean!) {\n    regenerateInterviewQuestion(input: { questionSetId: $questionSetId, questionId: $questionId, confirmed: $confirmed }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AvoidInterviewQuestion($questionSetId: ID!, $questionId: ID!, $expectedRevision: Int!) {\n    avoidInterviewQuestion(input: {questionSetId: $questionSetId, questionId: $questionId, expectedRevision: $expectedRevision}) {\n      saved errors\n    }\n  }\n"): (typeof documents)["\n  mutation AvoidInterviewQuestion($questionSetId: ID!, $questionId: ID!, $expectedRevision: Int!) {\n    avoidInterviewQuestion(input: {questionSetId: $questionSetId, questionId: $questionId, expectedRevision: $expectedRevision}) {\n      saved errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DeleteInterviewQuestion($questionSetId: ID!, $questionId: ID!) {\n    deleteInterviewQuestion(input: { questionSetId: $questionSetId, questionId: $questionId }) { errors }\n  }\n"): (typeof documents)["\n  mutation DeleteInterviewQuestion($questionSetId: ID!, $questionId: ID!) {\n    deleteInterviewQuestion(input: { questionSetId: $questionSetId, questionId: $questionId }) { errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CreateCustomInterviewQuestion($setType: InterviewQuestionSetTypeEnum!, $questionText: String!, $answerText: String!) {\n    createCustomInterviewQuestion(input: { setType: $setType, questionText: $questionText, answerText: $answerText }) {\n      errors questionSet { id }\n    }\n  }\n"): (typeof documents)["\n  mutation CreateCustomInterviewQuestion($setType: InterviewQuestionSetTypeEnum!, $questionText: String!, $answerText: String!) {\n    createCustomInterviewQuestion(input: { setType: $setType, questionText: $questionText, answerText: $answerText }) {\n      errors questionSet { id }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation GenerateInterviewMemoryAnchor($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    generateInterviewMemoryAnchor(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n"): (typeof documents)["\n  mutation GenerateInterviewMemoryAnchor($questionSetId: ID!, $questionId: ID!, $answerText: String!, $memoryAnchor: String!, $answerFormat: String, $answerDrafts: JSON) {\n    generateInterviewMemoryAnchor(input: { questionSetId: $questionSetId, questionId: $questionId, answerText: $answerText, memoryAnchor: $memoryAnchor, answerFormat: $answerFormat, answerDrafts: $answerDrafts }) {\n      errors errorCode aiTask { id status taskType errorMessage }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  fragment InterviewSnapshot on InterviewSession {\n    id status interviewType conversationMode executionMode speechPlaybackMode preparedRole revision answerCap currentQuestionPosition expiresAt\n    feedback { id status content attemptCount aiTaskId deadline }\n    review { operationId answerMessageId promptMessageId coaching }\n    setup { questionCount questionFormat difficulty interviewer focusAreas }\n    jobContext { id title company description requirements responsibilities niceToHaves }\n    questions { id content questionType position acceptedAnswerCount skipped liveFeedback }\n    messages { id questionId kind position content avoided acknowledgement spokenContent coaching careerReferences { id status canRetry attemptCount aiTaskId deadline references { sourceType sourceId title body } } clarification { id status explanation attemptCount aiTaskId deadline } }\n    operations { id questionId messageId kind status failureCode checkpoint submissionKey canRetry reviewTranscript expectedRevision }\n  }\n"): (typeof documents)["\n  fragment InterviewSnapshot on InterviewSession {\n    id status interviewType conversationMode executionMode speechPlaybackMode preparedRole revision answerCap currentQuestionPosition expiresAt\n    feedback { id status content attemptCount aiTaskId deadline }\n    review { operationId answerMessageId promptMessageId coaching }\n    setup { questionCount questionFormat difficulty interviewer focusAreas }\n    jobContext { id title company description requirements responsibilities niceToHaves }\n    questions { id content questionType position acceptedAnswerCount skipped liveFeedback }\n    messages { id questionId kind position content avoided acknowledgement spokenContent coaching careerReferences { id status canRetry attemptCount aiTaskId deadline references { sourceType sourceId title body } } clarification { id status explanation attemptCount aiTaskId deadline } }\n    operations { id questionId messageId kind status failureCode checkpoint submissionKey canRetry reviewTranscript expectedRevision }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query InterviewSession($id: ID!) { interviewSession(id: $id) { ...InterviewSnapshot } }\n"): (typeof documents)["\n  query InterviewSession($id: ID!) { interviewSession(id: $id) { ...InterviewSnapshot } }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  subscription InterviewSessionUpdated($id: ID!) { interviewSessionUpdated(id: $id) { ...InterviewSnapshot } }\n"): (typeof documents)["\n  subscription InterviewSessionUpdated($id: ID!) { interviewSessionUpdated(id: $id) { ...InterviewSnapshot } }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation StartInterview($careerFocus: String, $setup: InterviewSetupInput, $jobId: ID, $conversationMode: ConversationModeEnum) { startInterview(input: {careerFocus: $careerFocus, setup: $setup, jobId: $jobId, conversationMode: $conversationMode}) { interview { ...InterviewSnapshot } errors errorCode } }\n"): (typeof documents)["\n  mutation StartInterview($careerFocus: String, $setup: InterviewSetupInput, $jobId: ID, $conversationMode: ConversationModeEnum) { startInterview(input: {careerFocus: $careerFocus, setup: $setup, jobId: $jobId, conversationMode: $conversationMode}) { interview { ...InterviewSnapshot } errors errorCode } }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation StartInterviewFrom($fromInterviewId: ID!) { startInterview(input: {fromInterviewId: $fromInterviewId}) { interview { ...InterviewSnapshot } errors errorCode } }\n"): (typeof documents)["\n  mutation StartInterviewFrom($fromInterviewId: ID!) { startInterview(input: {fromInterviewId: $fromInterviewId}) { interview { ...InterviewSnapshot } errors errorCode } }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AuthorizeInterviewRecording($input: AuthorizeInterviewRecordingInput!) {\n    authorizeInterviewRecording(input: $input) { upload { mediaId uploadUrl headers expiresIn } errors }\n  }\n"): (typeof documents)["\n  mutation AuthorizeInterviewRecording($input: AuthorizeInterviewRecordingInput!) {\n    authorizeInterviewRecording(input: $input) { upload { mediaId uploadUrl headers expiresIn } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation RegisterInterviewRecording($input: RegisterInterviewRecordingInput!) {\n    registerInterviewRecording(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n"): (typeof documents)["\n  mutation RegisterInterviewRecording($input: RegisterInterviewRecordingInput!) {\n    registerInterviewRecording(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation SubmitInterviewTurn($input: SubmitInterviewTurnInput!) {\n    submitInterviewTurn(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n"): (typeof documents)["\n  mutation SubmitInterviewTurn($input: SubmitInterviewTurnInput!) {\n    submitInterviewTurn(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation RetryInterviewOperation($input: RetryInterviewOperationInput!) {\n    retryInterviewOperation(input: $input) { interview { ...InterviewSnapshot } errors errorCode }\n  }\n"): (typeof documents)["\n  mutation RetryInterviewOperation($input: RetryInterviewOperationInput!) {\n    retryInterviewOperation(input: $input) { interview { ...InterviewSnapshot } errors errorCode }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation InterviewPlayback($input: InterviewPlaybackInput!) {\n    interviewPlayback(input: $input) { playback { playbackUrl expiresIn contentType } errors }\n  }\n"): (typeof documents)["\n  mutation InterviewPlayback($input: InterviewPlaybackInput!) {\n    interviewPlayback(input: $input) { playback { playbackUrl expiresIn contentType } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation BeginInterview($interviewId: ID!) {\n    beginInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors }\n  }\n"): (typeof documents)["\n  mutation BeginInterview($interviewId: ID!) {\n    beginInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation JoinLiveInterview($interviewId: ID!) {\n    joinLiveInterview(input: {interviewId: $interviewId}) { url token roomName expiresAt interview { ...InterviewSnapshot } errors errorCode }\n  }\n"): (typeof documents)["\n  mutation JoinLiveInterview($interviewId: ID!) {\n    joinLiveInterview(input: {interviewId: $interviewId}) { url token roomName expiresAt interview { ...InterviewSnapshot } errors errorCode }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query LiveInterviewAllowance { me { id liveInterviewRefusal } }\n"): (typeof documents)["\n  query LiveInterviewAllowance { me { id liveInterviewRefusal } }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation EndLiveInterview($interviewId: ID!) {\n    endLiveInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors errorCode }\n  }\n"): (typeof documents)["\n  mutation EndLiveInterview($interviewId: ID!) {\n    endLiveInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors errorCode }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AbandonInterview($interviewId: ID!) {\n    abandonInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors }\n  }\n"): (typeof documents)["\n  mutation AbandonInterview($interviewId: ID!) {\n    abandonInterview(input: {interviewId: $interviewId}) { interview { ...InterviewSnapshot } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query RecentInterviewSessions {\n    recentInterviewSessions { id status createdAt currentQuestionPosition questions { id } jobContext { id title company } }\n  }\n"): (typeof documents)["\n  query RecentInterviewSessions {\n    recentInterviewSessions { id status createdAt currentQuestionPosition questions { id } jobContext { id title company } }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation StartRecordedTranscription($input: StartRecordedTranscriptionInput!) {\n    startRecordedTranscription(input: $input) { operationId interview { ...InterviewSnapshot } errors errorCode }\n  }\n"): (typeof documents)["\n  mutation StartRecordedTranscription($input: StartRecordedTranscriptionInput!) {\n    startRecordedTranscription(input: $input) { operationId interview { ...InterviewSnapshot } errors errorCode }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CancelRecordedTranscription($input: CancelRecordedTranscriptionInput!) {\n    cancelRecordedTranscription(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n"): (typeof documents)["\n  mutation CancelRecordedTranscription($input: CancelRecordedTranscriptionInput!) {\n    cancelRecordedTranscription(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation RequestInterviewClarification($input: RequestInterviewClarificationInput!) {\n    requestInterviewClarification(input: $input) {\n      clarification { id status explanation attemptCount aiTaskId deadline }\n      errors\n      errorCode\n    }\n  }\n"): (typeof documents)["\n  mutation RequestInterviewClarification($input: RequestInterviewClarificationInput!) {\n    requestInterviewClarification(input: $input) {\n      clarification { id status explanation attemptCount aiTaskId deadline }\n      errors\n      errorCode\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation SkipInterviewQuestion($input: SkipInterviewQuestionInput!) {\n    skipInterviewQuestion(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n"): (typeof documents)["\n  mutation SkipInterviewQuestion($input: SkipInterviewQuestionInput!) {\n    skipInterviewQuestion(input: $input) { interview { ...InterviewSnapshot } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AvoidInterviewPrompt($interviewId: ID!, $messageId: ID!) {\n    avoidInterviewPrompt(input: {interviewId: $interviewId, messageId: $messageId}) { saved errors errorCode }\n  }\n"): (typeof documents)["\n  mutation AvoidInterviewPrompt($interviewId: ID!, $messageId: ID!) {\n    avoidInterviewPrompt(input: {interviewId: $interviewId, messageId: $messageId}) { saved errors errorCode }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation RequestInterviewReferences($input: RequestInterviewReferencesInput!) {\n    requestInterviewReferences(input: $input) {\n      careerReferences { id status canRetry attemptCount aiTaskId deadline references { sourceType sourceId title body } }\n      errors\n      errorCode\n    }\n  }\n"): (typeof documents)["\n  mutation RequestInterviewReferences($input: RequestInterviewReferencesInput!) {\n    requestInterviewReferences(input: $input) {\n      careerReferences { id status canRetry attemptCount aiTaskId deadline references { sourceType sourceId title body } }\n      errors\n      errorCode\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation RequestInterviewSessionFeedback($input: RequestInterviewSessionFeedbackInput!) {\n    requestInterviewSessionFeedback(input: $input) {\n      feedback { id status content attemptCount aiTaskId deadline }\n      errors\n      errorCode\n    }\n  }\n"): (typeof documents)["\n  mutation RequestInterviewSessionFeedback($input: RequestInterviewSessionFeedbackInput!) {\n    requestInterviewSessionFeedback(input: $input) {\n      feedback { id status content attemptCount aiTaskId deadline }\n      errors\n      errorCode\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AuthorizeInterviewOutput($input: AuthorizeAiExecutionStreamInput!) {\n    authorizeAiExecutionStream(input: $input) { token expiresAt errors }\n  }\n"): (typeof documents)["\n  mutation AuthorizeInterviewOutput($input: AuthorizeAiExecutionStreamInput!) {\n    authorizeAiExecutionStream(input: $input) { token expiresAt errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ContinueInterview($interviewId: ID!, $operationId: ID!, $expectedRevision: Int!) {\n    continueInterview(input: {interviewId: $interviewId, operationId: $operationId, expectedRevision: $expectedRevision}) { interview { ...InterviewSnapshot } errors }\n  }\n"): (typeof documents)["\n  mutation ContinueInterview($interviewId: ID!, $operationId: ID!, $expectedRevision: Int!) {\n    continueInterview(input: {interviewId: $interviewId, operationId: $operationId, expectedRevision: $expectedRevision}) { interview { ...InterviewSnapshot } errors }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "fragment SavedInterviewRevision on InterviewSession { revision }"): (typeof documents)["fragment SavedInterviewRevision on InterviewSession { revision }"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AuthorizeInterviewTranscription($input: AuthorizeInterviewTranscriptionInput!) {\n    authorizeInterviewTranscription(input: $input) { captureId token errors errorCode }\n  }\n"): (typeof documents)["\n  mutation AuthorizeInterviewTranscription($input: AuthorizeInterviewTranscriptionInput!) {\n    authorizeInterviewTranscription(input: $input) { captureId token errors errorCode }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query JobBoardSearch($keyword: String!, $remoteOnly: Boolean!, $cursor: String, $experienceLevels: [JobBoardExperienceLevel!]!, $filters: JobBoardFiltersInput) {\n    jobBoardSearch(keyword: $keyword, remoteOnly: $remoteOnly, cursor: $cursor, experienceLevels: $experienceLevels, filters: $filters) {\n      listings {\n        id\n        title\n        company\n        location\n        description\n        applicationUrl\n        remoteType\n        published\n        employmentType\n        salaryText\n        salaryCurrency\n        hasRemote\n        savedJob { id }\n      }\n      nextCursor\n      retrievedAt\n      stale\n      errors\n    }\n  }\n"): (typeof documents)["\n  query JobBoardSearch($keyword: String!, $remoteOnly: Boolean!, $cursor: String, $experienceLevels: [JobBoardExperienceLevel!]!, $filters: JobBoardFiltersInput) {\n    jobBoardSearch(keyword: $keyword, remoteOnly: $remoteOnly, cursor: $cursor, experienceLevels: $experienceLevels, filters: $filters) {\n      listings {\n        id\n        title\n        company\n        location\n        description\n        applicationUrl\n        remoteType\n        published\n        employmentType\n        salaryText\n        salaryCurrency\n        hasRemote\n        savedJob { id }\n      }\n      nextCursor\n      retrievedAt\n      stale\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ImportJobBoardListing($listingId: ID!) {\n    importJobBoardListing(input: { listingId: $listingId }) {\n      job { id }\n      warnings\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation ImportJobBoardListing($listingId: ID!) {\n    importJobBoardListing(input: { listingId: $listingId }) {\n      job { id }\n      warnings\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query JobBoardLocations($query: String!) {\n    jobBoardLocations(query: $query) {\n      locations { kind providerId label }\n      errors\n    }\n  }\n"): (typeof documents)["\n  query JobBoardLocations($query: String!) {\n    jobBoardLocations(query: $query) {\n      locations { kind providerId label }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query JobBoardSearchIdeas {\n    me { id jobTitleSuggestions }\n  }\n"): (typeof documents)["\n  query JobBoardSearchIdeas {\n    me { id jobTitleSuggestions }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query Jobs {\n    jobs {\n      id\n      title\n      company\n      location\n      stage\n      url\n      createdAt\n    }\n  }\n"): (typeof documents)["\n  query Jobs {\n    jobs {\n      id\n      title\n      company\n      location\n      stage\n      url\n      createdAt\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query Job($id: ID!) {\n    job(id: $id) {\n      id\n      title\n      company\n      location\n      stage\n      url\n      description\n      notes\n      appliedAt\n      requirements\n      responsibilities\n      niceToHaves\n      gapResponses {\n        id\n        requirement\n        body\n        careerContext {\n          id\n        }\n      }\n      dismissedRequirements\n      latestGapAnalysis {\n        id\n        status\n        result\n        errorMessage\n        createdAt\n      }\n      resume {\n        id\n      }\n    }\n  }\n"): (typeof documents)["\n  query Job($id: ID!) {\n    job(id: $id) {\n      id\n      title\n      company\n      location\n      stage\n      url\n      description\n      notes\n      appliedAt\n      requirements\n      responsibilities\n      niceToHaves\n      gapResponses {\n        id\n        requirement\n        body\n        careerContext {\n          id\n        }\n      }\n      dismissedRequirements\n      latestGapAnalysis {\n        id\n        status\n        result\n        errorMessage\n        createdAt\n      }\n      resume {\n        id\n      }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation CreateJob($attributes: JobAttributesInput!) {\n    createJob(input: { attributes: $attributes }) {\n      job {\n        id\n      }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation CreateJob($attributes: JobAttributesInput!) {\n    createJob(input: { attributes: $attributes }) {\n      job {\n        id\n      }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation UpdateJob($id: ID!, $attributes: JobAttributesInput!) {\n    updateJob(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation UpdateJob($id: ID!, $attributes: JobAttributesInput!) {\n    updateJob(input: { id: $id, attributes: $attributes }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation MoveJobToStage($id: ID!, $stage: JobStageEnum!) {\n    moveJobToStage(input: { id: $id, stage: $stage }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation MoveJobToStage($id: ID!, $stage: JobStageEnum!) {\n    moveJobToStage(input: { id: $id, stage: $stage }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ArchiveJob($id: ID!) {\n    archiveJob(input: { id: $id }) {\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation ArchiveJob($id: ID!) {\n    archiveJob(input: { id: $id }) {\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ScrapeJob($url: String!) {\n    scrapeJob(input: { url: $url }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n"): (typeof documents)["\n  mutation ScrapeJob($url: String!) {\n    scrapeJob(input: { url: $url }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ParseJobPosting($text: String!) {\n    parseJobPosting(input: { text: $text }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n"): (typeof documents)["\n  mutation ParseJobPosting($text: String!) {\n    parseJobPosting(input: { text: $text }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query SkillMatches {\n    skills {\n      id\n      name\n      position\n    }\n  }\n"): (typeof documents)["\n  query SkillMatches {\n    skills {\n      id\n      name\n      position\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ParseResume($file: Upload!) {\n    parseResume(input: { file: $file }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n"): (typeof documents)["\n  mutation ParseResume($file: Upload!) {\n    parseResume(input: { file: $file }) {\n      aiTask {\n        id\n        status\n      }\n      errors\n      errorCode\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation ImportParsedResume($aiTaskId: ID!, $parsedResume: JSON!) {\n    importParsedResume(input: { aiTaskId: $aiTaskId, parsedResume: $parsedResume }) {\n      aiTask {\n        id\n        acceptedAt\n        result\n      }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation ImportParsedResume($aiTaskId: ID!, $parsedResume: JSON!) {\n    importParsedResume(input: { aiTaskId: $aiTaskId, parsedResume: $parsedResume }) {\n      aiTask {\n        id\n        acceptedAt\n        result\n      }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query TailorJob($id: ID!) {\n    job(id: $id) {\n      id\n      title\n      company\n      resume {\n        id\n        title\n        includeSummary\n        sections {\n          id\n          sectionType\n          title\n          position\n          content\n        }\n      }\n      latestTailoring {\n        id\n        status\n        acceptedAt\n        result\n        input\n        errorMessage\n      }\n    }\n  }\n"): (typeof documents)["\n  query TailorJob($id: ID!) {\n    job(id: $id) {\n      id\n      title\n      company\n      resume {\n        id\n        title\n        includeSummary\n        sections {\n          id\n          sectionType\n          title\n          position\n          content\n        }\n      }\n      latestTailoring {\n        id\n        status\n        acceptedAt\n        result\n        input\n        errorMessage\n      }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation StartResumeTailoring($jobId: ID!) {\n    startResumeTailoring(input: { jobId: $jobId }) {\n      aiTask {\n        id\n        status\n        input\n      }\n      errors\n      errorCode\n\n    }\n  }\n"): (typeof documents)["\n  mutation StartResumeTailoring($jobId: ID!) {\n    startResumeTailoring(input: { jobId: $jobId }) {\n      aiTask {\n        id\n        status\n        input\n      }\n      errors\n      errorCode\n\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation SaveTailoredResume($aiTaskId: ID!, $sections: JSON, $includeSummary: Boolean) {\n    saveTailoredResume(input: { aiTaskId: $aiTaskId, sections: $sections, includeSummary: $includeSummary }) {\n      resume {\n        id\n        title\n      }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation SaveTailoredResume($aiTaskId: ID!, $sections: JSON, $includeSummary: Boolean) {\n    saveTailoredResume(input: { aiTaskId: $aiTaskId, sections: $sections, includeSummary: $includeSummary }) {\n      resume {\n        id\n        title\n      }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation UpdateResume($id: ID!, $sections: JSON!, $includeSummary: Boolean, $sectionOrder: [ID!]) {\n    updateResume(input: { id: $id, sections: $sections, includeSummary: $includeSummary, sectionOrder: $sectionOrder }) {\n      resume {\n        id\n        title\n        includeSummary\n        sections {\n          id\n          sectionType\n          title\n          position\n          content\n        }\n      }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation UpdateResume($id: ID!, $sections: JSON!, $includeSummary: Boolean, $sectionOrder: [ID!]) {\n    updateResume(input: { id: $id, sections: $sections, includeSummary: $includeSummary, sectionOrder: $sectionOrder }) {\n      resume {\n        id\n        title\n        includeSummary\n        sections {\n          id\n          sectionType\n          title\n          position\n          content\n        }\n      }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query DefaultSectionOrder {\n    me {\n      id\n      resumeSectionOrder\n    }\n  }\n"): (typeof documents)["\n  query DefaultSectionOrder {\n    me {\n      id\n      resumeSectionOrder\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation SaveDefaultSectionOrder($order: [ResumeSectionTypeEnum!]!) {\n    updateProfile(input: { attributes: { resumeSectionOrder: $order } }) {\n      user {\n        id\n        resumeSectionOrder\n      }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation SaveDefaultSectionOrder($order: [ResumeSectionTypeEnum!]!) {\n    updateProfile(input: { attributes: { resumeSectionOrder: $order } }) {\n      user {\n        id\n        resumeSectionOrder\n      }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DeleteResume($id: ID!) {\n    deleteResume(input: { id: $id }) {\n      resume {\n        id\n      }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation DeleteResume($id: ID!) {\n    deleteResume(input: { id: $id }) {\n      resume {\n        id\n      }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query Resumes {\n    resumes {\n      id\n      title\n      updatedAt\n      job {\n        id\n        title\n        company\n      }\n    }\n  }\n"): (typeof documents)["\n  query Resumes {\n    resumes {\n      id\n      title\n      updatedAt\n      job {\n        id\n        title\n        company\n      }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query Resume($id: ID!) {\n    resume(id: $id) {\n      id\n      title\n      job {\n        id\n        title\n        company\n      }\n      includeSummary\n      sections {\n        id\n        sectionType\n        title\n        position\n        content\n      }\n    }\n  }\n"): (typeof documents)["\n  query Resume($id: ID!) {\n    resume(id: $id) {\n      id\n      title\n      job {\n        id\n        title\n        company\n      }\n      includeSummary\n      sections {\n        id\n        sectionType\n        title\n        position\n        content\n      }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation GenerateStudyGuide($jobId: ID!) {\n    generateStudyGuide(input: {jobId: $jobId}) {\n      aiTask { id status errorMessage createdAt studyGuideRetryAfterSeconds }\n      errors\n      errorCode\n\n    }\n  }\n"): (typeof documents)["\n  mutation GenerateStudyGuide($jobId: ID!) {\n    generateStudyGuide(input: {jobId: $jobId}) {\n      aiTask { id status errorMessage createdAt studyGuideRetryAfterSeconds }\n      errors\n      errorCode\n\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query StudyQuestionCollection($jobId: ID!, $cursor: String) {\n    job(id: $jobId) {\n      id\n      studyGuideDescriptionFingerprint\n      studyQuestionBatches(cursor: $cursor) {\n        batches { id result sourceDescriptionFingerprint outOfDate }\n        endCursor totalQuestions errors\n      }\n      latestStudyGuideTask { id status errorMessage createdAt studyGuideRetryAfterSeconds }\n    }\n  }\n"): (typeof documents)["\n  query StudyQuestionCollection($jobId: ID!, $cursor: String) {\n    job(id: $jobId) {\n      id\n      studyGuideDescriptionFingerprint\n      studyQuestionBatches(cursor: $cursor) {\n        batches { id result sourceDescriptionFingerprint outOfDate }\n        endCursor totalQuestions errors\n      }\n      latestStudyGuideTask { id status errorMessage createdAt studyGuideRetryAfterSeconds }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  query SummaryGeneration($targetKind: String!, $targetId: ID) {\n    summaryGeneration(targetKind: $targetKind, targetId: $targetId) {\n      stale\n      aiTask { id status result errorMessage acceptedAt }\n    }\n  }\n"): (typeof documents)["\n  query SummaryGeneration($targetKind: String!, $targetId: ID) {\n    summaryGeneration(targetKind: $targetKind, targetId: $targetId) {\n      stale\n      aiTask { id status result errorMessage acceptedAt }\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation StartSummaryGeneration($targetKind: String!, $targetId: ID) {\n    startSummaryGeneration(input: {targetKind: $targetKind, targetId: $targetId}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n"): (typeof documents)["\n  mutation StartSummaryGeneration($targetKind: String!, $targetId: ID) {\n    startSummaryGeneration(input: {targetKind: $targetKind, targetId: $targetId}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n      errorCode\n\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation AcceptSummaryGeneration($aiTaskId: ID!, $text: String!) {\n    acceptSummaryGeneration(input: {aiTaskId: $aiTaskId, text: $text}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation AcceptSummaryGeneration($aiTaskId: ID!, $text: String!) {\n    acceptSummaryGeneration(input: {aiTaskId: $aiTaskId, text: $text}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n    }\n  }\n"];
/**
 * The graphql function is used to parse GraphQL queries into a document that can be used by GraphQL clients.
 */
export function graphql(source: "\n  mutation DiscardSummaryGeneration($aiTaskId: ID!) {\n    discardSummaryGeneration(input: {aiTaskId: $aiTaskId}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n    }\n  }\n"): (typeof documents)["\n  mutation DiscardSummaryGeneration($aiTaskId: ID!) {\n    discardSummaryGeneration(input: {aiTaskId: $aiTaskId}) {\n      aiTask { id status result errorMessage acceptedAt }\n      errors\n    }\n  }\n"];

export function graphql(source: string) {
  return (documents as any)[source] ?? {};
}

export type DocumentType<TDocumentNode extends DocumentNode<any, any>> = TDocumentNode extends DocumentNode<  infer TType,  any>  ? TType  : never;